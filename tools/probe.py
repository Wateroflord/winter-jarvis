"""Ручная проверка поисковиков с машины CI (workflow «Probe search»)."""
import re
import sys

import requests

sys.path.insert(0, ".")
from jarvis import web  # noqa: E402

QUERIES = ["Baldur's Gate 3 patch", "Baldurs Gate 3 последний патч", "курс доллара к злотому", "новости Nvidia RTX 5070 Ti",
           "кто выиграл чемпионат мира по футболу 2022"]
VARIANTS = {
    "plain": {},
    "setlang_ru": {"setlang": "ru"},
    "mkt_ru": {"mkt": "ru-RU"},
    "mkt_en": {"mkt": "en-US"},
    "cc_pl": {"cc": "PL", "setlang": "ru"},
}
for q in QUERIES:
    for vn, extra in VARIANTS.items():
        try:
            r = requests.get("https://www.bing.com/search", params={"q": q, "format": "rss", **extra}, headers=web.UA, timeout=8)
            res = web.parse_bing_rss(r.text)
            print(f"\n## {q!r} [{vn}] HTTP {r.status_code}, {len(res)}")
            for x in res[:6]:
                print("  -", x["title"][:70], "|", x["url"][:70], "|", x["snippet"][:60])
        except Exception as e:  # noqa: BLE001
            print(q, vn, e)
for name, get, parse in web.ENGINES:
    try:
        r = get("курс доллара к злотому")
        print(f"\n### engine {name}: HTTP {r.status_code} len {len(r.text)} parsed {len(parse(r.text))} url {r.url[:90]}")
        print("   ", re.sub(r"\s+", " ", r.text[:300]))
    except Exception as e:  # noqa: BLE001
        print("engine", name, repr(e)[:200])
