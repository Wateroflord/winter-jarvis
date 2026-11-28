"""Интернет для мозга: погода (Open-Meteo), поиск (Tavily / Firecrawl → веб-поиск Ollama → DuckDuckGo/Yahoo/Bing → Википедия), чтение страниц. Всё бесплатно, без ключей."""
import html as htmllib
import re
import time
import urllib.parse
from datetime import datetime

import requests

from . import log

# Представляемся честно (без маскировки под браузер): если сайт не хочет отвечать программам — не обходим это.
UA = {"User-Agent": "Mozilla/5.0 (compatible; WinterJarvis/1.0; +https://github.com/Wateroflord/winter-jarvis)",
      "Accept-Language": "ru,uk;q=0.9,en;q=0.8"}
WIKI_UA = UA

# Настройки (Config) — подставляет Assistant: адрес Ollama и необязательный ключ API ollama.com.
CFG = None


def _cfg(key, default=""):
    try:
        return (CFG.get(key) if CFG is not None else None) or default
    except Exception:  # noqa: BLE001
        return default


def _ua_for(url: str):
    return UA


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


def _ollama_results(data, n):
    out = []
    for it in (data or {}).get("results", [])[:n]:
        url = it.get("url") or ""
        if url.startswith("http"):
            text = re.sub(r"\s+", " ", it.get("content") or "").strip()
            out.append({"title": _clean(it.get("title", "")) or url, "url": url,
                        "snippet": text[:700] + ("…" if len(text) > 700 else "")})
    return out


def tavily_search(query: str, n: int = 5):
    """Tavily — официальный поисковый API для ИИ. Без ключа (keyless) — бесплатно, но с ограничением частоты;
    со своим бесплатным ключом (app.tavily.com) — 1000 поисков в месяц. Возвращает (результаты, код ответа)."""
    key = str(_cfg("tavily_api_key", "")).strip()
    headers = {"Content-Type": "application/json", "User-Agent": UA["User-Agent"]}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    else:
        headers["X-Tavily-Access-Mode"] = "keyless"
    body = {"query": query, "max_results": max(1, min(10, n)), "search_depth": "basic"}
    r = requests.post("https://api.tavily.com/search", json=body, headers=headers, timeout=20)
    if not r.ok:
        log.get().info("tavily: HTTP %s %s", r.status_code, re.sub(r"\s+", " ", getattr(r, "text", "") or "")[:300])
        return [], r.status_code
    return _ollama_results(r.json(), n), r.status_code


def parse_firecrawl(data, n=5):
    d = (data or {}).get("data") or {}
    items = d.get("web") if isinstance(d, dict) else d  # v2: {"data": {"web": [...]}}; v1: {"data": [...]}
    out = []
    for it in (items or [])[:n]:
        url = it.get("url") or ""
        if url.startswith("http"):
            text = re.sub(r"\s+", " ", it.get("description") or it.get("markdown") or "").strip()
            out.append({"title": _clean(it.get("title", "")) or url, "url": url, "snippet": text[:700]})
    return out


def firecrawl_search(query: str, n: int = 5):
    """Firecrawl — официальный поисковый API; без ключа (keyless) бесплатно с дневным лимитом на IP,
    со своим бесплатным ключом — 1000 кредитов в месяц. Возвращает (результаты, код ответа)."""
    key = str(_cfg("firecrawl_api_key", "")).strip()
    headers = {"Content-Type": "application/json", "User-Agent": UA["User-Agent"]}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    r = requests.post("https://api.firecrawl.dev/v2/search", json={"query": query, "limit": max(1, min(10, n))},
                      headers=headers, timeout=25)
    if not r.ok:
        log.get().info("firecrawl: HTTP %s %s", r.status_code, re.sub(r"\s+", " ", getattr(r, "text", "") or "")[:300])
        return [], r.status_code
    return parse_firecrawl(r.json(), n), r.status_code


def _signin_from(r) -> str:
    try:
        url = (r.json() or {}).get("signin_url") or ""
    except ValueError:
        return ""
    return url if url.startswith("https://") else ""


def ollama_signin_url() -> str:
    """Ссылка входа в аккаунт Ollama для этого ПК, или ''.

    Локальная Ollama отдаёт её в ответе 401 на POST /api/me (так же делает «ollama signin»),
    в новых версиях — ещё и в ответе веб-поиска.
    """
    base = str(_cfg("ollama_url", "http://127.0.0.1:11434")).rstrip("/")
    url = ""
    for path, body in (("/api/me", None), ("/api/experimental/web_search", {"query": "ollama", "max_results": 1})):
        try:
            r = requests.post(base + path, json=body, timeout=15)
        except requests.RequestException:
            return ""
        if r.status_code in (401, 403):
            url = _signin_from(r)
            if url:
                break
        elif path == "/api/me" and r.ok:
            return ""  # вход уже выполнен
    if url:
        _state["signin_url"] = url
        log.get().info("ollama: ссылка для входа этого ПК: %s", url)
    return url


def ollama_user() -> str:
    """Имя аккаунта Ollama, если этот ПК уже подключён, иначе ''."""
    base = str(_cfg("ollama_url", "http://127.0.0.1:11434")).rstrip("/")
    try:
        r = requests.post(base + "/api/me", timeout=10)
        return str((r.json() or {}).get("name") or (r.json() or {}).get("email") or "") if r.ok else ""
    except (requests.RequestException, ValueError):
        return ""


def ollama_search(query: str, n: int = 5):
    """Официальный бесплатный веб-поиск Ollama.

    Локальная Ollama после «ollama signin» (бесплатный аккаунт) сама подписывает запрос — ключ не нужен.
    Если указан ключ API с ollama.com — запасной путь напрямую. Возвращает (результаты, код ответа).
    """
    body = {"query": query, "max_results": max(1, min(10, n))}
    base = str(_cfg("ollama_url", "http://127.0.0.1:11434")).rstrip("/")
    code = 0
    for path in ("/api/experimental/web_search", "/api/web_search"):
        try:
            r = requests.post(base + path, json=body, timeout=20)
        except requests.RequestException:
            break  # Ollama не запущена
        code = r.status_code
        if r.ok:
            return _ollama_results(r.json(), n), code
        log.get().info("ollama %s: HTTP %s %s", path, code, re.sub(r"\s+", " ", getattr(r, "text", "") or "")[:300])
        if code in (401, 403):  # не выполнен вход — второй путь не поможет
            url = _signin_from(r)
            if url and url != _state.get("signin_url"):
                log.get().info("ollama: нужен вход в аккаунт, ссылка для этого ПК: %s", url)
                _state["signin_url"] = url
            elif not _state.get("signin_url"):
                ollama_signin_url()
            break
        if code != 404:  # маршрут есть, но ответ плохой (лимит, сбой) — старое имя маршрута не поможет
            break
    key = str(_cfg("ollama_api_key", "")).strip()
    if key:
        r = requests.post("https://ollama.com/api/web_search", json=body, timeout=20,
                          headers={"Authorization": f"Bearer {key}"})
        code = r.status_code
        if r.ok:
            return _ollama_results(r.json(), n), code
    return [], code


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
    ("ddg", lambda q: requests.post("https://html.duckduckgo.com/html/", data={"q": q, "kl": "ru-ru"}, headers=UA, timeout=6),
     parse_ddg_html),
    ("yahoo", lambda q: requests.get("https://search.yahoo.com/search", params={"p": q, "ei": "UTF-8"}, headers=UA, timeout=6),
     parse_yahoo),
    ("bing", lambda q: requests.get("https://www.bing.com/search", params={"q": q, "setlang": "ru"}, headers=UA, timeout=6),
     parse_bing),
    ("mojeek", lambda q: requests.get("https://www.mojeek.com/search", params={"q": q}, headers=UA, timeout=6), parse_mojeek),
]

# Кто сработал последним — пробуем первым; кто отказал — не дёргаем 10 минут (не долбим тех, кто против ботов).
_state = {"best": None, "cool": {}, "last": "", "signin_url": ""}


def reset():
    """Снова пробовать все источники (например, после входа в Ollama)."""
    _state["cool"].clear()
    _state["best"] = None


def _dump(name, text):
    """Сохраняет страницу поиска, которую не удалось разобрать (только последнюю) — чтобы починить разбор."""
    try:
        from .paths import sub
        (sub("debug") / f"search_{name}.html").write_text(text[:400_000], encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def search(query: str, n: int = 5):
    """[{title, url, snippet}]: веб-поиск Ollama → обычные поисковики (кто пустит) → Википедия."""
    now = time.time()
    apis = [("tavily", tavily_search), ("firecrawl", firecrawl_search), ("ollama", ollama_search)]
    for name, fn in sorted(apis, key=lambda a: a[0] != _state["best"]):
        if _state["cool"].get(name, 0) > now:
            continue
        try:
            res, code = fn(query, n)
            log.get().info("поиск %s: HTTP %s, результатов %d", name, code, len(res))
            if res:
                _state["last"] = _state["best"] = name
                return res[:n]
            # 402 — платно (Ollama), 401/403 — нет входа или ключ неверный: не дёргаем полдня
            _state["cool"][name] = now + (12 * 3600 if code in (401, 402, 403) else 600 if code else 60)
        except Exception as e:  # noqa: BLE001
            log.get().info("поиск %s: %s", name, e.__class__.__name__)
            _state["cool"][name] = now + 120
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
                _state["best"] = _state["last"] = name
                return res[:n]
            _state["cool"][name] = now + 600
        except Exception as e:  # noqa: BLE001
            log.get().info("поиск %s: %s", name, e.__class__.__name__)
            _state["cool"][name] = now + 120
    try:
        res = _wiki(query)[:n]
        _state["last"] = "wikipedia" if res else ""
        return res
    except Exception as e:  # noqa: BLE001
        log.get().info("wiki: %s", e)
    _state["last"] = ""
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
    if _state["last"] == "wikipedia":
        lines.append("(ВАЖНО — скажи это пользователю: веб-поиск сейчас не ответил (скорее всего лимит бесплатного поиска), "
                     "поэтому искал только в Википедии. Помогает свой бесплатный ключ Tavily: Настройки Джарвиса → Мозг.)")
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
