"""Интернет для мозга: погода (Open-Meteo), поиск (Bing RSS / DuckDuckGo / Yahoo … → Википедия), чтение страниц. Всё бесплатно, без ключей."""
import html as htmllib
import json
import re
import time
import urllib.parse
from datetime import datetime

import requests

from . import log

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "ru,uk;q=0.9,en;q=0.8"}

# Википедия требует «честный» User-Agent с контактом, иначе отвечает 429.
WIKI_UA = {"User-Agent": "WinterJarvis/1.0 (https://github.com/Wateroflord/winter-jarvis; voice assistant)",
           "Accept-Language": "ru,uk;q=0.9,en;q=0.8"}


def _ua_for(url: str):
    return WIKI_UA if "wikipedia.org" in url or "wikimedia.org" in url else UA


WMO = {
    0: "ясно", 1: "в основном ясно", 2: "переменная облачность", 3: "пасмурно", 45: "туман", 48: "изморозь и туман",
    51: "лёгкая морось", 53: "морось", 55: "сильная морось", 56: "ледяная морось", 57: "сильная ледяная морось",
    61: "небольшой дождь", 63: "дождь", 65: "сильный дождь", 66: "ледяной дождь", 67: "сильный ледяной дождь",
    71: "небольшой снег", 73: "снег", 75: "сильный снег", 77: "снежная крупа", 80: "кратковременный дождь",
    81: "ливень", 82: "сильный ливень", 85: "снегопад", 86: "сильный снегопад", 95: "гроза", 96: "гроза с градом",
    99: "сильная гроза с градом",
}
DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


def _t(v):
    v = round(v)
    return f"{'+' if v > 0 else ''}{v}°"


def geocode(city: str):
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": city, "count": 1, "language": "ru", "format": "json"}, timeout=10)
    r.raise_for_status()
    res = (r.json().get("results") or [])
    if not res:
        # «Кракове» → «Краков»: пробуем без окончания падежа
        base = re.sub(r"(е|у|а|и|і|ом|ой|ові|еві)$", "", city.strip())
        if base != city.strip() and len(base) >= 3:
            return geocode(base)
        return None
    g = res[0]
    return {"name": g.get("name", city), "lat": g["latitude"], "lon": g["longitude"], "country": g.get("country", "")}


def weather(city: str, days: int = 1) -> str:
    """Текст о погоде: сейчас + несколько дней. Подходит и для голоса, и для нейросети."""
    g = geocode(city)
    if not g:
        return f"Не нашёл город «{city}»."
    days = max(1, min(7, int(days or 1)))
    r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
        "latitude": g["lat"], "longitude": g["lon"], "timezone": "auto", "forecast_days": max(2, days + 1),
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "wind_speed_unit": "ms"})
    r.raise_for_status()
    d = r.json()
    c = d.get("current", {})
    parts = [f"{g['name']}: сейчас {_t(c.get('temperature_2m', 0))}, ощущается как {_t(c.get('apparent_temperature', 0))}, "
             f"{WMO.get(c.get('weather_code'), 'без осадков')}, ветер {round(c.get('wind_speed_10m', 0))} м/с."]
    dl = d.get("daily", {})
    dates = dl.get("time", [])
    for i in range(1, min(len(dates), days + 1)):
        dt = datetime.fromisoformat(dates[i])
        name = "Завтра" if i == 1 else DAYS[dt.weekday()].capitalize()
        pr = dl.get("precipitation_probability_max", [None] * len(dates))[i]
        parts.append(f"{name} от {_t(dl['temperature_2m_min'][i])} до {_t(dl['temperature_2m_max'][i])}, "
                     f"{WMO.get(dl['weather_code'][i], '')}" + (f", осадки {pr}%" if pr is not None else "") + ".")
    return " ".join(parts)


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


def _ddg_url(href: str) -> str:
    if "uddg=" in href:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg")
        if q:
            return q[0]
    return href if href.startswith("http") else "https:" + href if href.startswith("//") else href


def parse_ddg_html(text: str):
    out = []
    blocks = re.split(r'(?=<a[^>]*class="result__a")', text)[1:]
    for b in blocks:
        tag = re.match(r"<a([^>]*)>(.*?)</a>", b, re.S)
        if not tag:
            continue
        href = re.search(r'href="([^"]+)"', tag.group(1))
        if not href:
            continue
        url = _ddg_url(htmllib.unescape(href.group(1)))
        if "duckduckgo.com/y.js" in url or "ad_provider" in url:  # реклама
            continue
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</(?:a|div|td)>', b, re.S)
        out.append({"title": _clean(tag.group(2)), "url": url, "snippet": _clean(sn.group(1)) if sn else ""})
    return out


def parse_ddg_lite(text: str):
    out = []
    links = re.findall(r"<a[^>]+href=\"([^\"]+)\"[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>", text, re.S)
    snips = re.findall(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", text, re.S)
    for i, (href, title) in enumerate(links):
        out.append({"title": _clean(title), "url": _ddg_url(htmllib.unescape(href)), "snippet": _clean(snips[i]) if i < len(snips) else ""})
    return out


def parse_bing(text: str):
    out = []
    for b in re.findall(r'<li class="b_algo"(.*?)</li>', text, re.S):
        a = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not a:
            continue
        sn = re.search(r"<p[^>]*>(.*?)</p>", b, re.S) or re.search(r'class="b_lineclamp\d?[^"]*"[^>]*>(.*?)</', b, re.S)
        out.append({"title": _clean(a.group(2)), "url": htmllib.unescape(a.group(1)), "snippet": _clean(sn.group(1)) if sn else ""})
    return out


_JUNK = re.compile(r"(bing\.com|microsoft\.com|msn\.com|duckduckgo\.com|mojeek\.com|brave\.com|google\.|gstatic|yahoo\.|yimg\.|"
                   r"javascript:|/search\?|/settings|/preferences|/privacy|/about|/help|/login|/account|/images\?|/videos\?)", re.I)


def parse_links(text: str, n: int = 8):
    """Запасной разбор любой страницы поиска: внешние ссылки с осмысленным текстом (не зависит от вёрстки)."""
    out, seen = [], set()
    for href, inner in re.findall(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', text, re.S):
        url = _yahoo_url(_ddg_url(htmllib.unescape(href)))
        title = _clean(inner)
        dom = urllib.parse.urlparse(url).netloc
        if _JUNK.search(url) or len(title) < 15 or dom in seen:
            continue
        seen.add(dom)
        out.append({"title": title[:150], "url": url, "snippet": ""})
        if len(out) >= n:
            break
    return out


def parse_mojeek(text: str):
    out = []
    for b in re.findall(r"<li[^>]*>(.*?)</li>", text, re.S):
        a = re.search(r'<a[^>]+class="title"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S) or \
            re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not a or not a.group(1).startswith("http"):
            continue
        sn = re.search(r'<p class="s"[^>]*>(.*?)</p>', b, re.S)
        out.append({"title": _clean(a.group(2)), "url": htmllib.unescape(a.group(1)), "snippet": _clean(sn.group(1)) if sn else ""})
    return out


def _clean_x(s: str) -> str:
    """Текст из RSS/JSON, где HTML бывает экранирован (&lt;b&gt;) или обёрнут в CDATA."""
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    return _clean(htmllib.unescape(s))


def parse_bing_rss(text: str):
    """Bing с format=rss отдаёт обычный XML без JavaScript — самый устойчивый вариант."""
    out = []
    for it in re.findall(r"<item>(.*?)</item>", text, re.S):
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        u = re.search(r"<link>(.*?)</link>", it, re.S)
        d = re.search(r"<description>(.*?)</description>", it, re.S)
        url = htmllib.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", u.group(1)).strip()) if u else ""
        if t and url.startswith("http"):
            out.append({"title": _clean_x(t.group(1)), "url": url, "snippet": _clean_x(d.group(1)) if d else ""})
    return out


def _yahoo_url(href: str) -> str:
    m = re.search(r"/RU=([^/]+)/R[KS]=", href)
    return urllib.parse.unquote(m.group(1)) if m else href


def parse_yahoo(text: str):
    out = []
    for b in re.split(r'(?=<div[^>]+class="[^"]*\balgo\b)', text)[1:]:
        a = re.search(r"<h3[^>]*>.*?<a([^>]*)>(.*?)</a>", b, re.S)
        if not a:
            continue
        href = re.search(r'href="([^"]+)"', a.group(1))
        if not href or "cbclk" in href.group(1):  # реклама
            continue
        url = _yahoo_url(htmllib.unescape(href.group(1)))
        if not url.startswith("http") or "yahoo.com" in urllib.parse.urlparse(url).netloc:
            continue
        al = re.search(r'aria-label="([^"]+)"', a.group(1))
        title = _clean(al.group(1)) if al else ""
        if not title:
            title = _clean(re.sub(r"<span[^>]*>.*?</span>", "", a.group(2), count=1, flags=re.S)) or _clean(a.group(2))
        sn = re.search(r'class="[^"]*compText[^"]*"[^>]*>(.*?)</div>', b, re.S)
        out.append({"title": title, "url": url, "snippet": _clean(sn.group(1)) if sn else ""})
    return out


def parse_ddg_js(text: str):
    """Ответ links.duckduckgo.com/d.js: JSON-массив внутри DDG.pageLayout.load('d', [...])."""
    i = text.find("DDG.pageLayout.load('d',")
    if i < 0:
        return []
    try:
        items, _ = json.JSONDecoder().raw_decode(text[i + len("DDG.pageLayout.load('d',"):].lstrip())
    except ValueError:
        return []
    out = []
    for it in items:
        url = it.get("u") or ""
        if not url.startswith("http") or "duckduckgo.com" in url:
            continue
        out.append({"title": _clean(it.get("t", "")), "url": url, "snippet": _clean(it.get("a", ""))})
    return out


def _ddg_api(q: str):
    s = requests.Session()
    s.headers.update(UA)
    r = s.get("https://duckduckgo.com/", params={"q": q, "kl": "ru-ru"}, timeout=6)
    m = re.search(r"vqd=[\"']?([\d-]+)", r.text)
    if not m:
        return r
    return s.get("https://links.duckduckgo.com/d.js", timeout=6, headers={"Referer": "https://duckduckgo.com/"},
                 params={"q": q, "vqd": m.group(1), "kl": "ru-ru", "l": "ru-ru", "s": "0", "df": "", "ex": "-1"})


def _wiki(query: str, lang="ru"):
    r = requests.get(f"https://{lang}.wikipedia.org/w/api.php", headers=WIKI_UA, timeout=10, params={
        "action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 3, "utf8": 1})
    r.raise_for_status()
    out = []
    for it in r.json().get("query", {}).get("search", []):
        out.append({"title": it["title"], "url": f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(it["title"].replace(" ", "_")),
                    "snippet": _clean(it.get("snippet", ""))})
    return out


ENGINES = [
    ("bing_rss", lambda q: requests.get("https://www.bing.com/search", params={"q": q, "format": "rss", "setlang": "ru"},
                                        headers=UA, timeout=6), parse_bing_rss),
    ("ddg", lambda q: requests.post("https://html.duckduckgo.com/html/", data={"q": q, "kl": "ru-ru"},
                                    headers={**UA, "Referer": "https://html.duckduckgo.com/"}, timeout=6), parse_ddg_html),
    ("ddg_api", _ddg_api, parse_ddg_js),
    ("yahoo", lambda q: requests.get("https://search.yahoo.com/search", params={"p": q, "ei": "UTF-8"}, headers=UA, timeout=6),
     parse_yahoo),
    ("bing", lambda q: requests.get("https://www.bing.com/search", params={"q": q, "setlang": "ru", "form": "QBLH"},
                                    headers=UA, cookies={"SRCHHPGUSR": "ADLT=OFF", "BCP": "AD=1&AL=1&SM=1"}, timeout=6),
     parse_bing),
    ("mojeek", lambda q: requests.get("https://www.mojeek.com/search", params={"q": q}, headers=UA, timeout=6), parse_mojeek),
]

# Кто сработал последним — пробуем первым; кто отказал (капча/лимит) — пропускаем 10 минут.
_state = {"best": None, "cool": {}}


def _dump(name, text):
    """Сохраняет страницу поиска, которую не удалось разобрать (только последнюю) — чтобы починить разбор."""
    try:
        from .paths import sub
        (sub("debug") / f"search_{name}.html").write_text(text[:400_000], encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def search(query: str, n: int = 5):
    """[{title, url, snippet}]: поисковики по очереди (последний удачный — первым), потом Википедия."""
    now = time.time()
    order = sorted(ENGINES, key=lambda e: e[0] != _state["best"])
    for name, get, parse in order:
        if _state["cool"].get(name, 0) > now:
            continue
        try:
            r = get(query)
            res = parse(r.text) if r.ok else []
            how = "разбор"
            if not res and r.status_code == 200:
                res, how = parse_links(r.text), "ссылки"
                if not res:
                    _dump(name, r.text)
            log.get().info("поиск %s: HTTP %s, результатов %d (%s)", name, r.status_code, len(res), how)
            if res:
                _state["best"] = name
                return res[:n]
            _state["cool"][name] = now + 600
        except Exception as e:  # noqa: BLE001
            log.get().info("поиск %s: %s", name, e.__class__.__name__)
            _state["cool"][name] = now + 120
    try:
        return _wiki(query)[:n]
    except Exception as e:  # noqa: BLE001
        log.get().info("wiki: %s", e)
    return []

def search_text(query: str) -> str:
    res = search(query)
    if not res:
        return "Поиск ничего не нашёл (или интернет недоступен)."
    if not any(r["snippet"] for r in res):
        # без описаний — сразу читаем первую страницу, чтобы мозгу было из чего отвечать
        try:
            top = read_page(res[0]["url"], 2500)
            res[0]["snippet"] = top
        except Exception:  # noqa: BLE001
            pass
    lines = []
    for i, r in enumerate(res, 1):
        dom = urllib.parse.urlparse(r["url"]).netloc.replace("www.", "")
        lines.append(f"{i}. {r['title']} ({dom}) — {r['snippet']} [{r['url']}]")
    return "\n".join(lines)


def read_page(url: str, limit: int = 3500) -> str:
    """Текст веб-страницы без разметки (для ответа на вопрос по найденной ссылке)."""
    r = requests.get(url, headers=_ua_for(url), timeout=12)
    r.raise_for_status()
    t = r.text
    t = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav|form)[^>]*>.*?</\1>", " ", t)
    m = re.search(r"(?is)<(article|main)[^>]*>(.*?)</\1>", t)
    if m and len(_clean(m.group(2))) > 400:
        t = m.group(2)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</li>", "\n", t)
    text = _clean(t)
    return text[:limit] + ("…" if len(text) > limit else "")
