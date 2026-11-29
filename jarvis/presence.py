"""Статус «во что играю» в Winter Chat: Джарвис видит запущенную игру и ставит статус «🎮 играет в Dota 2».
Когда игра закрыта — возвращает статус, который был до неё."""
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from . import log
from .paths import IS_WINDOWS

EMOJI = "🎮"
PREFIX = "играет в "

# Игры не из Steam (или чтобы не ждать Steam): имя exe → название.
KNOWN_EXE = {
    "dota2.exe": "Dota 2",
    "cs2.exe": "Counter-Strike 2",
    "robloxplayerbeta.exe": "Roblox",
    "hoi4.exe": "Hearts of Iron IV",
    "bg3.exe": "Baldur's Gate 3",
    "bg3_dx11.exe": "Baldur's Gate 3",
    "heroes3.exe": "Heroes of Might and Magic III",
    "h3hota.exe": "Heroes of Might and Magic III",
    "h3hota hd.exe": "Heroes of Might and Magic III",
    "gmod.exe": "Garry's Mod",
    "eldenring.exe": "Elden Ring",
    "minecraft.exe": "Minecraft",
    "valorant.exe": "Valorant",
    "valorant-win64-shipping.exe": "Valorant",
    "leagueoflegends.exe": "League of Legends",
    "league of legends.exe": "League of Legends",
    "fortniteclient-win64-shipping.exe": "Fortnite",
    "gta5.exe": "GTA V",
    "rdr2.exe": "Red Dead Redemption 2",
    "cyberpunk2077.exe": "Cyberpunk 2077",
    "witcher3.exe": "The Witcher 3",
    "terraria.exe": "Terraria",
    "stardew valley.exe": "Stardew Valley",
    "hollow_knight.exe": "Hollow Knight",
    "rocketleague.exe": "Rocket League",
    "overwatch.exe": "Overwatch 2",
    "r5apex.exe": "Apex Legends",
}
# Steam-«игры», которые не игры.
STEAM_SKIP = {"228980", "250820", "431960"}  # Steamworks Redistributables, SteamVR, Wallpaper Engine


def pick_game(steam_appid: str, steam_names: dict, processes, window_title: str = "") -> str:
    """Что сейчас запущено: игра из Steam (по RunningAppID), иначе известный exe. Пусто — ничего."""
    if steam_appid and steam_appid != "0" and steam_appid not in STEAM_SKIP:
        name = steam_names.get(steam_appid)
        if name:
            return name
    for p in processes:
        n = (p or "").lower()
        if n in KNOWN_EXE:
            return KNOWN_EXE[n]
        if n in ("javaw.exe", "java.exe") and "minecraft" in (window_title or "").lower():
            return "Minecraft"
    return ""


def is_ours(status: str, emoji: str) -> bool:
    return emoji == EMOJI and (status or "").startswith(PREFIX)


def until_text(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.000Z")


def _steam_running() -> str:
    if not IS_WINDOWS:
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            v, _ = winreg.QueryValueEx(k, "RunningAppID")
            return str(v)
    except OSError:
        return ""


def _processes():
    try:
        import psutil
        return [p.info.get("name") or "" for p in psutil.process_iter(["name"])]
    except Exception:  # noqa: BLE001
        return []


class Presence(threading.Thread):
    """Раз в 20 секунд смотрит, во что играем, и обновляет статус в Winter Chat."""

    def __init__(self, cfg):
        super().__init__(name="presence", daemon=True)
        self.cfg = cfg
        self.game = ""
        self.status = "выключено"
        self._names = {}
        self._names_at = 0.0
        self._set_at = 0.0
        self._wake = threading.Event()

    def poke(self):
        self._wake.set()

    def detect(self) -> str:
        if time.time() - self._names_at > 600:
            try:
                from .steamtools import installed_names
                self._names = installed_names()
            except Exception:  # noqa: BLE001
                self._names = {}
            self._names_at = time.time()
        title = ""
        try:
            from .winapi import foreground_title
            title = foreground_title()
        except Exception:  # noqa: BLE001
            pass
        return pick_game(_steam_running(), self._names, _processes(), title)

    def run(self):
        while True:
            try:
                if self.cfg.get("f_presence", True) and IS_WINDOWS:
                    self.tick()
                elif self.game:
                    self._apply("")  # выключили — вернуть старый статус
            except Exception as e:  # noqa: BLE001
                self.status = f"нет связи с Winter Chat ({e.__class__.__name__})"
            self._wake.wait(20)
            self._wake.clear()

    def tick(self):
        game = self.detect()
        # Пока играем — раз в 30 минут продлеваем статус (он сам гаснет через 3 часа, если ПК выключили).
        if game != self.game or (game and time.time() - self._set_at > 1800):
            self._apply(game)
        self.status = f"сейчас: {game}" if game else "игра не запущена"

    def _apply(self, game: str):
        from .winterchat import read_login
        login = read_login()
        if not login:
            self.status = "нет входа в Winter Chat на этом ПК"
            return
        server, token, me, _ = login
        h = {"Authorization": token}
        if game:
            if not self.game:
                # Запоминаем свой статус, чтобы вернуть после игры.
                r = requests.get(f"{server}/api/collections/users/records/{me}", headers=h, timeout=10,
                                 params={"fields": "status,status_emoji,status_until"})
                if r.ok:
                    u = r.json()
                    if not is_ours(u.get("status", ""), u.get("status_emoji", "")):
                        self.cfg.set("presence_prev", {k: u.get(k, "") for k in ("status", "status_emoji", "status_until")})
            body = {"status": PREFIX + game, "status_emoji": EMOJI,
                    "status_until": until_text(datetime.now(timezone.utc) + timedelta(hours=3))}
            log.get().info("статус: играет в %s", game)
        else:
            prev = self.cfg.get("presence_prev") or {}
            body = {"status": prev.get("status", ""), "status_emoji": prev.get("status_emoji", ""),
                    "status_until": prev.get("status_until", "")}
            log.get().info("статус: игра закрыта")
        r = requests.patch(f"{server}/api/collections/users/records/{me}", headers=h, json=body, timeout=10)
        r.raise_for_status()
        self.game = game
        self._set_at = time.time()
