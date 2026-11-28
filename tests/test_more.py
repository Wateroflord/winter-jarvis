"""Сценарии, Steam, файлы, удалёнка, Silero, живой перевод, переключатели возможностей."""
import json

from jarvis import filetools, llm, remote, router, scenarios, silero, steamtools


def test_scenarios_clean_find():
    sc = scenarios.clean({"name": "Режим работы", "phrases": "работаем, рабочий режим",
                          "steps": [{"do": "open", "arg": "Unity Hub"}, {"do": "bad"}, {"do": "volume", "arg": 40}]})
    assert sc["phrases"] == ["Режим работы", "работаем", "рабочий режим"]
    assert sc["steps"] == [{"do": "open", "arg": "Unity Hub"}, {"do": "volume", "arg": "40"}]
    scs = scenarios.upsert([], sc)
    for t in ["режим работы", "Режим работы!", "включи режим работы", "запусти сценарий режим работы", "работаем"]:
        assert scenarios.find(scs, t) is sc, t
    assert scenarios.find(scs, "открой стим") is None
    assert scenarios.clean({"name": "пусто", "steps": []}) is None
    scs2, ok = scenarios.remove(scs, "режим работы")
    assert ok and scs2 == []
    assert scenarios.describe(sc) == "«Режим работы»: открыть Unity Hub, громкость 40"


def test_scenario_runner_order():
    class A:
        def __init__(self):
            self.log = []

        def __getattr__(self, n):
            return lambda arg: self.log.append((n, arg))

    a, done = A(), []
    sc = scenarios.clean({"name": "x", "steps": [{"do": "open", "arg": "Steam"}, {"do": "say", "arg": "ок"}]})
    import threading
    ev = threading.Event()
    scenarios.run(sc, a, lambda d, e: (done.append((d, e)), ev.set()))
    ev.wait(5)
    assert a.log == [("step_open", "Steam"), ("step_say", "ок")] and done == [(2, [])]


VDF = '''"UserLocalConfigStore"
{
  "Software" { "valve" { "Steam" { "apps" {
     "1086940" { "LastPlayed" "1764000000" "Playtime" "6000" }
     "570" { "Playtime" "30" }
     "10" { "LastPlayed" "1" }
  } } } }
}'''


def test_steam_vdf(tmp_path, monkeypatch):
    d = steamtools.parse_vdf(VDF)
    apps = steamtools._ci(d, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    assert apps["1086940"]["Playtime"] == "6000"
    root = tmp_path
    (root / "userdata" / "42" / "config").mkdir(parents=True)
    (root / "userdata" / "42" / "config" / "localconfig.vdf").write_text(VDF, encoding="utf-8")
    monkeypatch.setattr(steamtools, "_steam_root", lambda: str(root))
    assert steamtools.playtimes("42") == {"1086940": (6000, 1764000000), "570": (30, 0)}
    monkeypatch.setattr(steamtools, "installed_names", lambda: {"1086940": "Baldur's Gate 3", "570": "Dota 2"})
    assert steamtools.playtime_text("бг3").startswith("Baldur's Gate 3: 100 ч")
    assert "всего 100 ч" in steamtools.playtime_text()


def test_files_sort_and_undo(tmp_path):
    for n in ["a.jpg", "b.PNG", "song.mp3", "setup.exe", "x.unknown", "load.crdownload"]:
        (tmp_path / n).write_text("1")
    (tmp_path / "Изображения").mkdir()
    (tmp_path / "Изображения" / "a.jpg").write_text("old")
    plan = filetools.plan_sort(tmp_path)
    assert sorted(plan["Изображения"]) == ["a.jpg", "b.PNG"] and plan["Другое"] == ["x.unknown"]
    assert "load.crdownload" not in sum(plan.values(), [])
    assert "5 файлов" in filetools.describe_plan(plan)
    filetools.apply_sort(tmp_path, plan)
    assert (tmp_path / "Изображения" / "a (1).jpg").exists() and (tmp_path / "Музыка" / "song.mp3").exists()
    filetools.undo_sort()
    assert (tmp_path / "a.jpg").read_text() == "1" and (tmp_path / "song.mp3").exists()


def test_find_files(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "Резюме Стас.pdf").write_text("x")
    (tmp_path / "other.txt").write_text("x")
    found = filetools.find_files("резюме", roots=[tmp_path])
    assert found and found[0].endswith("Резюме Стас.pdf")


def test_remote_new_commands():
    items = [{"author": "me", "text": "открой стим", "created": "2026-11-28 20:00:02.000Z"},
             {"author": "me", "text": "🤖 Готово.", "created": "2026-11-28 20:00:03.000Z"},
             {"author": "other", "text": "выключи пк", "created": "2026-11-28 20:00:04.000Z"},
             {"author": "me", "text": "старое", "created": "2026-11-28 19:00:00.000Z"},
             {"author": "me", "text": "громкость 30", "created": "2026-11-28 20:00:01.000Z"}]
    got = remote.new_commands(items, "me", "2026-11-28 19:30:00.000Z")
    assert [m["text"] for m in got] == ["громкость 30", "открой стим"]


def test_silero_numbers():
    assert silero.num_words(0) == "ноль"
    assert silero.num_words(21) == "двадцать один"
    assert silero.num_words(1002) == "одна тысяча два"
    assert silero.num_words(2345678) == "два миллиона триста сорок пять тысяч шестьсот семьдесят восемь"
    assert silero.prepare("Сейчас -6° и 40%") == "Сейчас -шесть градусов и сорок процентов"


def test_live_intents():
    assert router.match("включи перевод экрана").args["source"] == "screen"
    assert router.match("выключи перевод").args == {"on": False}
    assert router.match("переведи что на экране").name == "translate_screen"


def test_tools_follow_features():
    names = {t["function"]["name"] for t in llm.tools_for({})}
    assert {"create_scenario", "steam_playtime", "find_files", "live_translate", "look_at_screen"} <= names
    off = {t["function"]["name"] for t in llm.tools_for({"f_steam": False, "f_files": False, "f_vision": False,
                                                          "llm_internet": False})}
    assert not {"steam_playtime", "find_files", "look_at_screen", "weather", "internet_search"} & off
    assert "open_app" in off
    json.dumps(llm.TOOLS)  # схема инструментов сериализуется для Ollama


def test_loopback_error_text():
    from jarvis.livetr import loopback_error
    assert "колонки" in loopback_error(RuntimeError("Error 0x80070490"))
    assert "звук ПК" in loopback_error(RuntimeError("boom"))


def test_parse_screen_and_changed():
    import numpy as np
    from jarvis.livetr import changed, parse_screen
    assert parse_screen("нет") == ("", "")
    assert parse_screen("ОРИГИНАЛ: Press any key\nПЕРЕВОД: Нажмите любую клавишу") == ("Press any key", "Нажмите любую клавишу")
    assert parse_screen("Привет мир") == ("", "Привет мир")
    assert parse_screen("ОРИГИНАЛ: -\nПЕРЕВОД: нет") == ("", "")
    a = np.zeros((36, 64), dtype=np.int16)
    b = a.copy()
    b[0, :10] = 255  # тикнули часы в углу
    assert not changed(a, b)
    assert changed(a, a + 40)
    assert changed(None, a)


def test_steam_best_account_skips_empty(monkeypatch):
    from jarvis import steamtools
    monkeypatch.setattr(steamtools, "accounts", lambda: [("1", "Old"), ("2", "Main")])
    monkeypatch.setattr(steamtools, "playtimes", lambda a: {} if a == "1" else {"570": (600, 0)})
    monkeypatch.setattr(steamtools, "installed_names", lambda: {"570": "Dota 2"})
    assert steamtools.best_account()[0] == "2"
    assert steamtools.playtime_text("дота 2").startswith("Dota 2: 10 ч")


def test_scenario_commands():
    from jarvis import scenarios
    scs = [scenarios.clean({"name": "проверка", "steps": [{"do": "wait", "arg": "1"}]})]
    assert scenarios.command(scs, "запусти сценарий проверка")[0] == "run"
    assert scenarios.command(scs, "удали сценарий проверка") == ("delete", "проверка")
    assert scenarios.command(scs, "какие у меня сценарии?") == ("list", None)
    assert scenarios.command(scs, "сколько времени") is None
    assert scenarios.command(scs, "создай сценарий «мои игры»: открой Steam") is None
