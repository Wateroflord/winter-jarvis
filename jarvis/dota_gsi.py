"""Авто-клипы в Dota 2: игра сама сообщает Джарвису о киллах и победе (Game State Integration),
а Джарвис сохраняет клип — без нажатия клавиши.

Нужно один раз: Steam → Dota 2 → Свойства → Параметры запуска: -gamestateintegration
Файл настроек для Доты Джарвис кладёт сам.
"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import log

PORT = 53215
CFG_NAME = "gamestate_integration_jarvis.cfg"
CFG_TEXT = """"Jarvis Clips"
{
    "uri"        "http://127.0.0.1:%d/"
    "timeout"    "5.0"
    "buffer"     "0.1"
    "throttle"   "0.5"
    "heartbeat"  "30.0"
    "data"
    {
        "provider"  "1"
        "map"       "1"
        "player"    "1"
        "hero"      "1"
    }
}
""" % PORT

MULTI_WINDOW = 18.0   # секунд между киллами, чтобы считалось одной серией (как в Доте)
SETTLE = 5.0          # ждём после последнего килла, чтобы в клип попало продолжение
COOLDOWN = 15.0       # не чаще одного авто-клипа

NAMES = {1: "Убийство", 2: "Двойное убийство", 3: "Тройное убийство", 4: "Ultra Kill"}


def burst_name(n: int) -> str:
    return NAMES.get(n, "Rampage!")


class ClipLogic:
    """Решает, когда сохранить клип. feed() — каждое сообщение игры, tick() — раз в секунду.
    mode: "all" — каждый килл, "multi" — серии от двух киллов и победа, "off"."""

    def __init__(self, mode: str = "multi"):
        self.mode = mode
        self.match = None
        self.kills = None
        self.burst = []          # время киллов текущей серии
        self.pending_at = 0.0    # когда сохранить
        self.pending_label = ""
        self.last_clip = -1e9
        self.won = False

    def feed(self, data: dict, now: float):
        m = data.get("map") or {}
        p = data.get("player") or {}
        match = m.get("matchid") or m.get("match_id")
        if match != self.match:
            self.match, self.kills, self.burst, self.won = match, None, [], False
        kills = p.get("kills")
        if isinstance(kills, int):
            if self.kills is not None and kills > self.kills:
                for _ in range(min(kills - self.kills, 5)):
                    self._kill(now)
            self.kills = kills
        team = (p.get("team_name") or "").lower()
        win = (m.get("win_team") or "none").lower()
        if team and win == team and not self.won and self.mode != "off":
            self.won = True
            self.pending_at = now + 3
            self.pending_label = "Победа"

    def _kill(self, now: float):
        self.burst = [t for t in self.burst if now - t <= MULTI_WINDOW] + [now]
        n = len(self.burst)
        if self.mode == "all" or (self.mode == "multi" and n >= 2):
            self.pending_at = now + SETTLE
            self.pending_label = burst_name(n)

    def tick(self, now: float):
        """Метка клипа, если пора сохранять, иначе None."""
        if not self.pending_at or now < self.pending_at:
            return None
        label = self.pending_label
        self.pending_at, self.pending_label = 0.0, ""
        if now - self.last_clip < COOLDOWN and label != "Победа":
            return None
        self.last_clip = now
        self.burst = []
        return label


def dota_cfg_dirs():
    """Папки gamestate_integration во всех библиотеках Steam, где стоит Dota 2."""
    from .steamtools import _ci, _steam_root, parse_vdf
    root = _steam_root()
    if not root:
        return []
    libs = [root]
    try:
        lf = parse_vdf(open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace").read())
        libs += [v["path"] for v in _ci(lf, "libraryfolders").values() if isinstance(v, dict) and v.get("path")]
    except (OSError, ValueError):
        pass
    out = []
    for lib in dict.fromkeys(libs):
        game = os.path.join(lib, "steamapps", "common", "dota 2 beta", "game", "dota")
        if os.path.isdir(game):
            out.append(os.path.join(game, "cfg", "gamestate_integration"))
    return out


def install_cfg() -> bool:
    ok = False
    for d in dota_cfg_dirs():
        try:
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, CFG_NAME)
            if not os.path.exists(p) or open(p, encoding="utf-8").read() != CFG_TEXT:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(CFG_TEXT)
            ok = True
        except OSError as e:
            log.get().warning("dota gsi cfg: %s", e)
    return ok


class DotaClips:
    """Слушает Доту на 127.0.0.1:53215 и вызывает on_clip(метка), когда пора сохранять."""

    def __init__(self, cfg, on_clip):
        self.cfg = cfg
        self.on_clip = on_clip
        self.logic = ClipLogic(cfg.get("clips_dota") or "multi")
        self.status = "выключено"
        self._server = None
        self._last_msg = 0.0

    def start(self):
        if self._server:
            return
        found = install_cfg()
        logic = self.logic
        owner = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    data = json.loads(self.rfile.read(n) or b"{}")
                    owner._last_msg = time.time()
                    logic.mode = owner.cfg.get("clips_dota") or "multi"
                    logic.feed(data, time.time())
                except Exception as e:  # noqa: BLE001
                    log.get().info("dota gsi: %s", e)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", PORT), H)
        except OSError as e:
            self.status = f"порт {PORT} занят: {e}"
            return
        threading.Thread(target=self._server.serve_forever, name="dota-gsi", daemon=True).start()
        threading.Thread(target=self._ticker, name="dota-gsi-tick", daemon=True).start()
        self.status = ("жду Доту" if found else "Dota 2 не найдена в Steam") + \
            " (в параметрах запуска Доты должно быть -gamestateintegration)"

    def stop(self):
        s, self._server = self._server, None
        if s:
            s.shutdown()
        self.status = "выключено"

    def _ticker(self):
        while self._server:
            label = self.logic.tick(time.time())
            if label:
                try:
                    self.on_clip(label)
                except Exception as e:  # noqa: BLE001
                    log.get().warning("авто-клип: %s", e)
            if time.time() - self._last_msg < 60:
                self.status = "Дота на связи — клипы сохраняются сами"
            time.sleep(1)
