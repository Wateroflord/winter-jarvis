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


def test_parse_yahoo():
    page = """<div class="dd algo algo-sr relsrch Sr"><div class="compTitle"><h3 class="title tc d-ib w-100p">
    <a class="d-ib fz-20" href="https://r.search.yahoo.com/_ylt=Awr/RV=2/RE=17/RO=10/RU=https%3a%2f%2flarian.com%2fnews%2fpatch-8/RK=2/RS=abc-"
    referrerpolicy="origin" target="_blank" aria-label="Patch 8 | Larian Studios"><span class="d-ib">larian.com › news</span>Patch 8 | Larian Studios</a></h3></div>
    <div class="compText aAbs"><p class="fz-14"><span class=" fc-falcon">Patch 8 brings <b>photo mode</b></span></p></div></div>
    <div class="dd algo"><h3><a href="https://r.search.yahoo.com/cbclk/ad">Ad</a></h3></div>"""
    assert web.parse_yahoo(page) == [{"title": "Patch 8 | Larian Studios", "url": "https://larian.com/news/patch-8",
                                     "snippet": "Patch 8 brings photo mode"}]


def test_search_prefers_last_working_engine(monkeypatch):
    calls = []

    class R:
        def __init__(self, code, text=""):
            self.status_code, self.text, self.ok = code, text, code == 200

    def eng(name, code, res):
        return (name, lambda q: calls.append(name) or R(code), lambda t: list(res))

    good = [{"title": "T", "url": "https://x.com", "snippet": "s"}]
    monkeypatch.setattr(web, "ENGINES", [eng("a", 202, []), eng("b", 200, good), eng("c", 200, good)])
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}, "last": ""})
    monkeypatch.setattr(web, "ollama_search", lambda q, n=5: ([], 401))
    monkeypatch.setattr(web, "tavily_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "firecrawl_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "_dump", lambda *a: None)
    assert web.search("q") == good and calls == ["a", "b"]
    calls.clear()
    assert web.search("q2") == good and calls == ["b"]  # «a» на паузе, «b» первым


def test_ollama_search(monkeypatch):
    seen = []

    class R:
        def __init__(self, code, data=None):
            self.status_code, self.ok, self._d = code, code == 200, data

        def json(self):
            return self._d

    def fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
        seen.append((url, (headers or {}).get("Authorization")))
        if url.startswith("http://127.0.0.1"):
            return R(401)
        return R(200, {"results": [{"title": "Patch 8", "url": "https://larian.com/news/patch-8", "content": "Photo  mode\nand more"},
                                   {"title": "bad", "url": "", "content": ""}]})

    class Cfg(dict):
        pass

    monkeypatch.setattr(web.requests, "post", fake_post)
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}, "last": "", "signin_url": ""})
    monkeypatch.setattr(web, "CFG", Cfg(ollama_url="http://127.0.0.1:11434"))
    assert web.ollama_search("bg3") == ([], 401)  # без входа и без ключа — пусто
    # поиск получил 401, потом спросил у Ollama ссылку для входа (/api/me, затем веб-поиск)
    assert [u for u, _ in seen] == ["http://127.0.0.1:11434/api/experimental/web_search",
                                    "http://127.0.0.1:11434/api/me",
                                    "http://127.0.0.1:11434/api/experimental/web_search"]
    seen.clear()
    monkeypatch.setattr(web, "CFG", Cfg(ollama_url="http://127.0.0.1:11434", ollama_api_key="k1"))
    res, code = web.ollama_search("bg3")
    assert code == 200 and res == [{"title": "Patch 8", "url": "https://larian.com/news/patch-8", "snippet": "Photo mode and more"}]
    assert seen[-1] == ("https://ollama.com/api/web_search", "Bearer k1")


def test_search_text_hints_when_only_wikipedia(monkeypatch):
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}, "last": ""})
    monkeypatch.setattr(web, "ollama_search", lambda q, n=5: ([], 401))
    monkeypatch.setattr(web, "tavily_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "firecrawl_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "ENGINES", [])
    monkeypatch.setattr(web, "_wiki", lambda q: [{"title": "Краков", "url": "https://ru.wikipedia.org/wiki/Краков", "snippet": "город"}])
    t = web.search_text("краков")
    assert "Tavily" in t and "Краков (ru.wikipedia.org) — город" in t


def test_ollama_signin_url_from_401(monkeypatch):
    class R:
        status_code, ok = 401, False

        def json(self):
            return {"error": "unauthorized", "signin_url": "https://ollama.com/connect?name=PC&key=abc"}

    monkeypatch.setattr(web.requests, "post", lambda *a, **k: R())
    monkeypatch.setattr(web, "CFG", {"ollama_url": "http://127.0.0.1:11434"})
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}, "last": "", "signin_url": ""})
    assert web.ollama_signin_url() == "https://ollama.com/connect?name=PC&key=abc"
    web._state["signin_url"] = ""
    assert web.ollama_search("q") == ([], 401) and web._state["signin_url"].startswith("https://ollama.com/connect")


def test_ollama_user(monkeypatch):
    class R:
        def __init__(self, code, d):
            self.status_code, self.ok, self._d = code, code == 200, d

        def json(self):
            return self._d

    monkeypatch.setattr(web, "CFG", {"ollama_url": "http://127.0.0.1:11434"})
    monkeypatch.setattr(web.requests, "post", lambda *a, **k: R(200, {"name": "water"}))
    assert web.ollama_user() == "water"
    monkeypatch.setattr(web.requests, "post", lambda *a, **k: R(401, {"error": "unauthorized"}))
    assert web.ollama_user() == ""


def test_tavily_keyless_and_key(monkeypatch):
    seen = []

    class R:
        status_code, ok, text = 200, True, ""

        def json(self):
            return {"query": "q", "results": [{"title": "Patch 8", "url": "https://larian.com/p8", "content": "Photo mode", "score": 0.9}]}

    def fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
        seen.append((url, dict(headers), json))
        return R()

    monkeypatch.setattr(web.requests, "post", fake_post)
    monkeypatch.setattr(web, "CFG", {})
    res, code = web.tavily_search("bg3", 3)
    assert code == 200 and res == [{"title": "Patch 8", "url": "https://larian.com/p8", "snippet": "Photo mode"}]
    url, h, body = seen[-1]
    assert url == "https://api.tavily.com/search" and h["X-Tavily-Access-Mode"] == "keyless" and "Authorization" not in h
    assert body["query"] == "bg3" and body["max_results"] == 3
    monkeypatch.setattr(web, "CFG", {"tavily_api_key": "tvly-1"})
    web.tavily_search("bg3")
    assert seen[-1][1]["Authorization"] == "Bearer tvly-1" and "X-Tavily-Access-Mode" not in seen[-1][1]


def test_search_uses_tavily_first_and_pauses_paid_ollama(monkeypatch):
    good = [{"title": "T", "url": "https://x.com", "snippet": "s"}]
    monkeypatch.setattr(web, "_state", {"best": None, "cool": {}, "last": "", "signin_url": ""})
    monkeypatch.setattr(web, "ENGINES", [])
    monkeypatch.setattr(web, "tavily_search", lambda q, n=5: (good, 200))
    monkeypatch.setattr(web, "ollama_search", lambda q, n=5: (_ for _ in ()).throw(AssertionError("не нужен")))
    assert web.search("q") == good and web._state["last"] == "tavily"
    monkeypatch.setattr(web, "tavily_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "firecrawl_search", lambda q, n=5: ([], 429))
    monkeypatch.setattr(web, "ollama_search", lambda q, n=5: ([], 402))
    monkeypatch.setattr(web, "_wiki", lambda q: [])
    web._state["cool"].clear()
    web.search("q")
    assert web._state["cool"]["ollama"] - web._state["cool"]["tavily"] > 3600  # платный Ollama — на полдня


def test_parse_firecrawl():
    v2 = {"success": True, "data": {"web": [{"url": "https://larian.com/p8", "title": "Patch 8", "description": "Photo  mode",
                                              "position": 1}, {"url": "", "title": "x"}]}}
    assert web.parse_firecrawl(v2) == [{"title": "Patch 8", "url": "https://larian.com/p8", "snippet": "Photo mode"}]
    v1 = {"success": True, "data": [{"url": "https://a.com", "title": "A", "description": "d"}]}
    assert web.parse_firecrawl(v1) == [{"title": "A", "url": "https://a.com", "snippet": "d"}]
