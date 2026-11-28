from jarvis import web

DDG = """<div class="result"><h2 class="result__title">
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fru.wikipedia.org%2Fwiki%2F%D0%9A%D1%80%D0%B0%D0%BA%D0%BE%D0%B2&amp;rut=abc">Краков — <b>Википедия</b></a></h2>
<a class="result__snippet" href="x">Краков — город на юге <b>Польши</b>.</a></div>
<div class="result"><a class="result__a" href="https://duckduckgo.com/y.js?ad_provider=1">Реклама</a></div>
<div class="result"><h2><a href="https://example.com/a" class="result__a">Второй</a></h2><div class="result__snippet">Текст 2</div></div>"""


def test_parse_ddg_html():
    res = web.parse_ddg_html(DDG)
    assert res[0] == {"title": "Краков — Википедия", "url": "https://ru.wikipedia.org/wiki/Краков",
                      "snippet": "Краков — город на юге Польши."}
    assert len(res) == 2 and res[1]["url"] == "https://example.com/a" and res[1]["snippet"] == "Текст 2"


def test_weather_text(monkeypatch):
    class R:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

        def raise_for_status(self):
            pass

    def fake_get(url, params=None, **k):
        if "geocoding" in url:
            return R({"results": [{"name": "Краков", "latitude": 50.06, "longitude": 19.94}]})
        return R({"current": {"temperature_2m": -2.4, "apparent_temperature": -6.1, "weather_code": 71, "wind_speed_10m": 3.6},
                  "daily": {"time": ["2026-11-28", "2026-11-29"], "temperature_2m_min": [-5, -4.6],
                            "temperature_2m_max": [0, 1.2], "weather_code": [71, 3], "precipitation_probability_max": [80, 10]}})

    monkeypatch.setattr(web.requests, "get", fake_get)
    t = web.weather("Кракове")
    assert t == "Краков: сейчас −2°, ощущается как −6°, небольшой снег, ветер 4 м/с. Завтра от −5° до +1°, пасмурно, осадки 10%.".replace("−", "-")


BING = """<ol id="b_results"><li class="b_algo" data-id=""><div class="b_tpcn"></div><h2 class=""><a href="https://larian.com/news" h="ID=SERP">Larian <strong>News</strong></a></h2>
<div class="b_caption"><p class="b_lineclamp2">Патч 8 для <strong>Baldur's Gate 3</strong> вышел.</p></div></li>
<li class="b_ad"><h2><a href="https://ad.example">Ad</a></h2></li></ol>"""


def test_parse_bing():
    res = web.parse_bing(BING)
    assert res == [{"title": "Larian News", "url": "https://larian.com/news", "snippet": "Патч 8 для Baldur's Gate 3 вышел."}]


def test_parse_links_generic():
    page = """<a href="https://www.bing.com/x">Bing link that is long enough</a>
    <a href="https://store.steampowered.com/news/app/1086940">Baldur's Gate 3 — Patch 8 Release Notes</a>
    <a href="https://store.steampowered.com/other">Second link from the same domain here</a>
    <a href="https://larian.com/x">short</a>
    <a href="https://www.pcgamer.com/bg3-patch-8"><span>BG3 patch 8 is out <b>now</b> — everything new</span></a>"""
    res = web.parse_links(page)
    assert [r["url"] for r in res] == ["https://store.steampowered.com/news/app/1086940", "https://www.pcgamer.com/bg3-patch-8"]
    assert res[1]["title"] == "BG3 patch 8 is out now — everything new"


def test_parse_mojeek():
    page = """<ul class="results-standard"><li class="r1"><a class="ob" href="https://larian.com/">larian.com</a>
    <h2><a class="title" href="https://larian.com/news/patch-8">Patch 8 | Larian Studios</a></h2>
    <p class="s">Patch 8 brings <strong>photo mode</strong></p></li></ul>"""
    assert web.parse_mojeek(page) == [{"title": "Patch 8 | Larian Studios", "url": "https://larian.com/news/patch-8",
                                      "snippet": "Patch 8 brings photo mode"}]


def test_parse_bing_rss():
    rss = """<?xml version="1.0" encoding="utf-8" ?><rss version="2.0"><channel><title>Bing: bg3</title>
    <item><title>Patch 8 | Larian Studios</title><link>https://larian.com/news/patch-8</link>
    <description>Patch 8 brings &lt;b&gt;photo mode&lt;/b&gt; &amp; more</description><pubDate>Mon, 01 Jan 2026</pubDate></item>
    <item><title><![CDATA[Второй]]></title><link>https://example.com/?a=1&amp;b=2</link><description></description></item>
    </channel></rss>"""
    assert web.parse_bing_rss(rss) == [
        {"title": "Patch 8 | Larian Studios", "url": "https://larian.com/news/patch-8", "snippet": "Patch 8 brings photo mode & more"},
        {"title": "Второй", "url": "https://example.com/?a=1&b=2", "snippet": ""}]


def test_parse_yahoo():
    page = """<div class="dd algo algo-sr relsrch Sr"><div class="compTitle"><h3 class="title tc d-ib w-100p">
    <a class="d-ib fz-20" href="https://r.search.yahoo.com/_ylt=Awr/RV=2/RE=17/RO=10/RU=https%3a%2f%2flarian.com%2fnews%2fpatch-8/RK=2/RS=abc-"
    referrerpolicy="origin" target="_blank" aria-label="Patch 8 | Larian Studios"><span class="d-ib">larian.com › news</span>Patch 8 | Larian Studios</a></h3></div>
    <div class="compText aAbs"><p class="fz-14"><span class=" fc-falcon">Patch 8 brings <b>photo mode</b></span></p></div></div>
    <div class="dd algo"><h3><a href="https://r.search.yahoo.com/cbclk/ad">Ad</a></h3></div>"""
    assert web.parse_yahoo(page) == [{"title": "Patch 8 | Larian Studios", "url": "https://larian.com/news/patch-8",
                                     "snippet": "Patch 8 brings photo mode"}]


def test_parse_ddg_js():
    js = ("if (DDG.deep) DDG.deep.setUpstream(\"bingv7aa\");DDG.pageLayout.load('a',[]);"
          "if (DDG.pageLayout) DDG.pageLayout.load('d',[{\"a\":\"Patch 8 brings <b>photo mode</b>\",\"t\":\"Patch 8\","
          "\"u\":\"https://larian.com/news/patch-8\"},{\"u\":\"https://duckduckgo.com/y.js?ad\",\"t\":\"ad\"},{\"n\":\"/d.js?q=x&s=10\"}]);"
          "DDG.duckbar.load('images');")
    assert web.parse_ddg_js(js) == [{"title": "Patch 8", "url": "https://larian.com/news/patch-8", "snippet": "Patch 8 brings photo mode"}]


def test_search_prefers_last_working_engine(monkeypatch):
    calls = []

    class R:
        def __init__(self, code, text=""):
            self.status_code, self.text, self.ok = code, text, code == 200

    def eng(name, code, res):
        return (name, lambda q: calls.append(name) or R(code), lambda t: list(res))

    good = [{"title": "T", "url": "https://x.com", "snippet": "s"}]
    monkeypatch.setattr(web, "ENGINES", [eng("a", 202, []), eng("b", 200, good), eng("c", 200, good)])
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}})
    monkeypatch.setattr(web, "_dump", lambda *a: None)
    assert web.search("q") == good and calls == ["a", "b"]
    calls.clear()
    assert web.search("q2") == good and calls == ["b"]  # «a» на паузе, «b» первым
