"""Брифинг, Unity/Roblox, Winter Chat, игровой режим — разбор данных без сети и без Windows."""
import time
from email.utils import formatdate

from jarvis import devtools, news, router, winapi, winterchat

RSS = """<rss><channel><item><title>Nvidia board replaces CEO Jensen Huang - Reuters</title>
<link>https://news.google.com/x</link><pubDate>%s</pubDate>
<source url="https://www.reuters.com">Reuters</source></item>
<item><title><![CDATA[Polska: nowy rząd &amp; budżet]]></title><pubDate>bad</pubDate></item></channel></rss>""" % formatdate(time.time() - 3600, usegmt=True)


def test_parse_rss():
    items = news.parse_rss(RSS)
    assert items[0]["title"] == "Nvidia board replaces CEO Jensen Huang" and items[0]["source"] == "Reuters"
    assert items[0]["ts"] > 0
    assert items[1]["title"] == "Polska: nowy rząd & budżet" and items[1]["ts"] == 0


def test_digest_uses_cache(monkeypatch):
    monkeypatch.setattr(news, "_cache", {"tech": (9e12, news.parse_rss(RSS))})
    d = news.digest(("tech",), 5)
    assert d.startswith("[технологии]") and "Jensen Huang" in d


def test_briefing_intent():
    for t in ["доброе утро", "Доброе утро, Джарвис", "доброго ранку", "какие новости", "что нового в мире", "брифинг"]:
        assert router.match(t).name == "briefing", t
    assert router.match("привет").name == "hello"


def test_unity_hub_projects():
    data = {"schema_version": "v1", "data": {
        "C:/Dev/FalseMemory": {"title": "FalseMemory", "path": "C:/Dev/FalseMemory", "version": "6000.0.40f1",
                               "lastModified": 200},
        "C:/Dev/RPG": {"title": "DarkRPG", "path": "C:/Dev/RPG", "version": "2022.3.5f1", "lastModified": 300}}}
    ps = devtools.parse_hub_projects(data)
    assert [p["name"] for p in ps] == ["DarkRPG", "FalseMemory"]
    assert devtools._best(ps, "фолс мемори", lambda x: x["name"])["name"] == "FalseMemory"
    assert devtools._best(ps, "совсем другое", lambda x: x["name"]) is None


def test_extract_errors():
    log = "\n".join([
        "Refreshing native plugins",
        "Assets/Scripts/Player.cs(12,5): error CS0103: The name 'speed' does not exist in the current context",
        "Assets/Scripts/Player.cs(12,5): error CS0103: The name 'speed' does not exist in the current context",
        "NullReferenceException: Object reference not set to an instance of an object",
        "Warning: something minor error-free",
    ])
    errs = devtools.extract_errors(log)
    assert len(errs) == 2 and "CS0103" in errs[0] and errs[1].startswith("NullReference")


def test_parse_places():
    text = "Моя игра = https://www.roblox.com/games/1234567890/Elden\nТест=987654\nмусор\nпусто = нет"
    assert devtools.parse_places(text) == [{"name": "Моя игра", "place_id": "1234567890"},
                                           {"name": "Тест", "place_id": "987654"}]


def test_winterchat_find_target():
    targets = [{"id": "c1", "name": "Кирилл", "group": False, "aliases": ["kirill2007"]},
               {"id": "c2", "name": "Пацаны", "group": True, "aliases": []},
               {"id": "c3", "name": "Стас", "group": False, "aliases": ["stas"]}]
    assert winterchat.find_target(targets, "Кириллу")["id"] == "c1"
    assert winterchat.find_target(targets, "kirill")["id"] == "c1"
    assert winterchat.find_target(targets, "пацанам")["id"] == "c2"
    assert winterchat.find_target(targets, "Маме") is None


def test_game_window():
    assert winapi.is_game_window(True, r"E:\Steam\steamapps\common\BG3\bin\bg3.exe")
    assert winapi.is_game_window(False, r"E:\Steam\steamapps\common\Hades\Hades.exe")
    assert winapi.is_game_window(True, r"C:\Program Files\Google\Chrome\Application\chrome.exe")  # видео на весь экран
    assert not winapi.is_game_window(False, r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    assert not winapi.is_game_window(True, r"C:\Windows\explorer.exe")
    assert not winapi.is_game_window(True, r"C:\Users\Water\AppData\Local\Programs\Jarvis\jarvis.exe")


def test_send_needs_yes_in_next_turn(monkeypatch):
    sent = []
    monkeypatch.setattr(winterchat, "send_message", lambda to, text: (sent.append((to, text)), (True, "Кирилл"))[1])
    monkeypatch.setattr(winterchat, "resolve_name", lambda who: "Кирилл")

    class Holder:
        pending_send = None

    h = Holder()
    r = winterchat.tool_send(h, True, {"to": "Кириллу", "text": "буду через час", "_turn": 5})
    assert "НЕ отправлено" in r and not sent
    # модель сразу же «подтвердила» сама в той же реплике — нельзя
    winterchat.tool_send(h, True, {"to": "Кириллу", "text": "буду через час", "confirmed": True, "_turn": 5})
    assert not sent
    # пользователь сказал «да» — следующая реплика
    r = winterchat.tool_send(h, True, {"to": "Кириллу", "text": "буду через час", "confirmed": True, "_turn": 6})
    assert sent == [("Кириллу", "буду через час")] and r.startswith("отправлено")
    winterchat.tool_send(h, False, {"to": "Стасу", "text": "го", "_turn": 7})
    assert sent[-1] == ("Стасу", "го")


def test_translate_intents():
    cases = {
        "Как по-польски «где здесь касса?»": ("translate", {"lang": "pl", "text": "где здесь касса"}),
        "переведи на английский я опоздаю на работу": ("translate", {"lang": "en", "text": "я опоздаю на работу"}),
        "переведи спасибо на немецкий": ("translate", {"lang": "de", "text": "спасибо"}),
        "як польською де каса": ("translate", {"lang": "pl", "text": "де каса"}),
        "переведи что продавец скажет по-польски": ("listen_foreign", {"lang": "pl"}),
        "переведи с английского": ("listen_foreign", {"lang": "en"}),
    }
    for text, (name, args) in cases.items():
        it = router.match(text)
        assert it and (it.name, it.args) == (name, args), text
    assert router.match("как дела").name == "howru"


def test_scan_unity_projects(tmp_path):
    p = tmp_path / "Games" / "FalseMemory"
    (p / "ProjectSettings").mkdir(parents=True)
    (p / "Assets").mkdir()
    (p / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.40f1\n", encoding="utf-8")
    (tmp_path / "Games" / "NotUnity").mkdir()
    found = devtools.scan_unity_projects([tmp_path], depth=3)
    assert [(x["name"], x["version"]) for x in found] == [("FalseMemory", "6000.0.40f1")]
