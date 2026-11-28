"""Громкие новости для брифинга: заголовки из RSS-лент Google News (обычные публичные ленты для RSS-читалок).

Мир и технологии — из англоязычной ленты (там самые громкие истории вроде отставок глав компаний),
плюс главное в Польше и Украине. Пересказывает по-русски уже «мозг».
"""
import html as htmllib
import re
import time
from email.utils import parsedate_to_datetime

import requests

from . import log
from .web import UA

FEEDS = {
    "world": "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en",
    "tech": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en",
    "business": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en",
    "poland": "https://news.google.com/rss?hl=pl&gl=PL&ceid=PL:pl",
    "ukraine": "https://news.google.com/rss?hl=uk&gl=UA&ceid=UA:uk",
}
TOPIC_NAMES = {"world": "мир", "tech": "технологии", "business": "бизнес", "poland": "Польша", "ukraine": "Украина"}

_cache = {}  # лента → (время, заголовки)


def parse_rss(text: str, n: int = 8):
    """[{title, source, ts}] из RSS. В Google News заголовок кончается « - Источник»."""
    out = []
    for it in re.findall(r"<item>(.*?)</item>", text, re.S):
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        if not t:
            continue
        title = htmllib.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))).strip()
        src = re.search(r"<source[^>]*>(.*?)</source>", it, re.S)
        source = htmllib.unescape(src.group(1)).strip() if src else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3].strip()
        ts = 0.0
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        if d:
            try:
                ts = parsedate_to_datetime(d.group(1).strip()).timestamp()
            except (TypeError, ValueError):
                ts = 0.0
        if title:
            out.append({"title": title, "source": source, "ts": ts})
        if len(out) >= n:
            break
    return out


def headlines(topic: str, n: int = 8):
    url = FEEDS.get(topic, FEEDS["world"])
    hit = _cache.get(topic)
    if hit and time.time() - hit[0] < 900:
        return hit[1][:n]
    r = requests.get(url, headers=UA, timeout=10)
    r.raise_for_status()
    items = parse_rss(r.text, 15)
    _cache[topic] = (time.time(), items)
    return items[:n]


def digest(topics=("world", "tech", "business", "poland", "ukraine"), n: int = 6) -> str:
    """Текст для мозга: свежие заголовки по темам (за последние ~сутки, если дата известна)."""
    lines, now = [], time.time()
    for tp in topics:
        try:
            items = [x for x in headlines(tp, n + 4) if not x["ts"] or now - x["ts"] < 36 * 3600][:n]
        except Exception as e:  # noqa: BLE001
            log.get().info("новости %s: %s", tp, e)
            continue
        if items:
            lines.append(f"[{TOPIC_NAMES.get(tp, tp)}]")
            lines += [f"- {x['title']}" + (f" ({x['source']})" if x["source"] else "") for x in items]
    return "\n".join(lines)
