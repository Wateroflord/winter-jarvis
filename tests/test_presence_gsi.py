"""Статус «во что играю» и авто-клипы в Доте — логика без Windows, Steam и Доты."""
from datetime import datetime

from jarvis import clips, dota_gsi, presence


def test_pick_game_steam_first():
    names = {"570": "Dota 2", "228980": "Steamworks Common Redistributables"}
    assert presence.pick_game("570", names, ["explorer.exe"]) == "Dota 2"
    assert presence.pick_game("228980", names, ["explorer.exe"]) == ""
    assert presence.pick_game("0", names, ["RobloxPlayerBeta.exe"]) == "Roblox"
    assert presence.pick_game("", {}, ["javaw.exe"], "Minecraft 1.21") == "Minecraft"
    assert presence.pick_game("", {}, ["javaw.exe"], "IntelliJ IDEA") == ""
    assert presence.pick_game("", {}, ["chrome.exe", "Discord.exe"]) == ""


def test_status_is_ours():
    assert presence.is_ours("играет в Dota 2", "🎮")
    assert not presence.is_ours("на работе", "🛒")
    assert presence.until_text(datetime(2026, 11, 29, 12, 0)).endswith(".000Z")


def payload(kills, match="1", team="radiant", win="none"):
    return {"map": {"matchid": match, "win_team": win}, "player": {"kills": kills, "team_name": team}}


def test_multikill_one_clip_after_series():
    lg = dota_gsi.ClipLogic("multi")
    lg.feed(payload(0), 0)
    lg.feed(payload(1), 10)
    assert lg.tick(16) is None  # одиночный килл в режиме «серии» — без клипа
    lg.feed(payload(2), 20)
    lg.feed(payload(3), 24)
    assert lg.tick(26) is None  # ждём, вдруг будет ещё
    assert lg.tick(29.5) == "Тройное убийство"
    assert lg.tick(31) is None


def test_every_kill_mode_and_cooldown():
    lg = dota_gsi.ClipLogic("all")
    lg.feed(payload(0), 0)
    lg.feed(payload(1), 100)
    assert lg.tick(105) == "Убийство"
    lg.feed(payload(2), 140)
    assert lg.tick(145) == "Убийство"  # серия закончилась (> 18 с)
    lg.feed(payload(3), 146)
    assert lg.tick(151) is None  # слишком скоро после прошлого клипа


def test_new_match_resets_and_win():
    lg = dota_gsi.ClipLogic("multi")
    lg.feed(payload(5, match="a"), 0)
    lg.feed(payload(0, match="b"), 10)  # новый матч — счёт с нуля, не «-5 киллов»
    assert lg.kills == 0
    lg.feed(payload(0, match="b", win="radiant"), 2000)
    assert lg.tick(2003) == "Победа"
    lg.feed(payload(0, match="b", win="radiant"), 2004)
    assert lg.tick(2010) is None  # победа один раз


def test_off_mode_and_names():
    lg = dota_gsi.ClipLogic("off")
    lg.feed(payload(0), 0)
    lg.feed(payload(3), 1)
    lg.feed(payload(0, win="radiant"), 2)
    assert lg.tick(100) is None
    assert dota_gsi.burst_name(2) == "Двойное убийство"
    assert dota_gsi.burst_name(5) == "Rampage!"
    assert '"uri"        "http://127.0.0.1:53215/"' in dota_gsi.CFG_TEXT


def test_clip_name_with_label():
    assert clips.clip_name(datetime(2026, 1, 2, 3, 4, 5), "Rampage!") == "Клип Rampage! 2026-01-02 03-04-05.mp4"
    assert clips.clip_name(datetime(2026, 1, 2, 3, 4, 5), 'a/b:c') == "Клип abc 2026-01-02 03-04-05.mp4"
