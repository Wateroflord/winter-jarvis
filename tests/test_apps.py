import pytest

from jarvis.apps_index import AppEntry, AppIndex, key, similarity


@pytest.mark.parametrize("spoken,name", [
    ("стим", "Steam"),
    ("дискорд", "Discord"),
    ("телеграм", "Telegram Desktop"),
    ("спотифай", "Spotify"),
    ("бг три", "Baldur's Gate 3"),
    ("балдурс гейт 3", "Baldur's Gate 3"),
    ("обс студио", "OBS Studio"),
    ("юнити хаб", "Unity Hub"),
    ("винтер чат", "Winter Chat"),
    ("гаррис мод", "Garry's Mod"),
    ("джарвис", "Jarvis"),
])
def test_similarity(spoken, name):
    assert similarity(spoken, name) >= 0.7, (spoken, name, key(spoken), key(name), similarity(spoken, name))


def test_index_find():
    idx = AppIndex()
    idx.entries += [
        AppEntry("Steam", "steam.lnk"), AppEntry("Discord", "discord.lnk"), AppEntry("Telegram Desktop", "tg.lnk"),
        AppEntry("Baldur's Gate 3", "steam://rungameid/1086940", "game"), AppEntry("Minecraft Launcher", "mc"),
        AppEntry("Hearts of Iron IV", "steam://rungameid/394360", "game"), AppEntry("Google Chrome", "chrome.lnk"),
    ]
    assert idx.find("стим")[0].name == "Steam"
    assert idx.find("дискорд")[0].name == "Discord"
    assert idx.find("хойку")[0].name == "Hearts of Iron IV"
    assert idx.find("бг3")[0].name == "Baldur's Gate 3"
    assert idx.find("майнкрафт")[0].name == "Minecraft Launcher"
    assert idx.find("хром")[0].name == "Google Chrome"
    assert idx.find("ютуб")[0].kind == "site"
    assert idx.find("блокнот")[0].target == "notepad.exe"
    e, s = idx.find("спотифай")
    assert e.kind == "missing" and e.name == "Spotify"


def test_unrelated_low_score():
    assert similarity("холодильник", "Steam") < 0.6
    assert similarity("бабушка", "Discord") < 0.6
