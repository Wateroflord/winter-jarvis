"""Самопроверка собранного Jarvis.exe в GitHub Actions: Jarvis.exe --selftest ПАПКА

1. Все тяжёлые библиотеки попали в сборку и импортируются.
2. Быстрые команды распознаются.
3. Каждый виджет HUD рисуется (картинки — в папку), плюс общий вид экрана.
4. Голос Piper синтезирует фразу, а Whisper распознаёт её обратно (весь путь «уши — голос» внутри exe).
"""
import importlib
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path


def run(argv):
    out = Path(argv[argv.index("--selftest") + 1] if len(argv) > argv.index("--selftest") + 1 else "selftest")
    out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("JARVIS_HOME", tempfile.mkdtemp(prefix="jarvis-selftest-"))
    if "--gui" not in argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    rep = {"python": sys.version, "frozen": bool(getattr(sys, "frozen", False)), "checks": {}, "errors": []}

    def check(name, fn, soft=False):
        t = time.time()
        try:
            res = fn()
            rep["checks"][name] = {"ok": True, "result": res, "sec": round(time.time() - t, 2)}
        except Exception as e:  # noqa: BLE001
            # soft — внешний сервис (погода, поиск): его сбой не мешает выпуску, но видно в отчёте
            rep["checks"][name] = {"ok": soft, "soft_fail": soft, "error": f"{e.__class__.__name__}: {e}",
                                   "sec": round(time.time() - t, 2)}
            rep["errors"].append(f"{name}: {traceback.format_exc()}")

    mods = ["numpy", "sounddevice", "psutil", "requests", "faster_whisper", "ctranslate2", "onnxruntime", "piper",
            "pynvml", "PySide6.QtNetwork", "jarvis.assistant", "jarvis.app", "jarvis.ui.settings", "soundcard",
            "jarvis.livetr", "jarvis.ui.live", "jarvis.remote", "jarvis.silero", "jarvis.steamtools", "jarvis.filetools", "jarvis.clips",
            "jarvis.presence", "jarvis.dota_gsi"]
    if sys.platform == "win32":
        mods += ["pycaw.pycaw", "comtypes", "winrt.windows.media.control", "jarvis.ui.hotkeys"]
    for m in mods:
        check(f"import {m}", lambda m=m: str(getattr(importlib.import_module(m), "__version__", "ok")))

    def routes():
        from jarvis.router import match
        cases = {"открой стим": "open", "громкость 50": "volume", "таймер на 5 минут": "timer", "сколько времени": "time"}
        bad = {k: (match(k).name if match(k) else None) for k, v in cases.items() if not match(k) or match(k).name != v}
        if bad:
            raise AssertionError(bad)
        return "ok"
    check("router", routes)

    check("hud", lambda: _hud(out))

    def gpu_urls():
        from jarvis.downloads import pypi_wheel_url
        from jarvis.gpu_pack import PACKAGES
        return [pypi_wheel_url(p, min_version=lo, below=hi)[2] for p, lo, hi in PACKAGES]
    if "--no-models" not in argv:
        check("gpu pack files", gpu_urls)

    if "--no-models" not in argv:
        from jarvis import web

        def weather():
            t = web.weather("Краков", 2)
            if "сейчас" not in t:
                raise AssertionError(t)
            return t
        check("internet: weather", weather, soft=True)

        def search():
            r = web.search("Baldur's Gate 3 Larian")
            if not r:
                raise AssertionError("пусто")
            return {"источник": web._state.get("last"), "результаты": [x["title"] for x in r]}
        check("internet: search", search, soft=True)

        def engines():
            res = {}
            for name, get, parse in web.ENGINES:
                try:
                    r = get("Baldur's Gate 3 patch")
                    (out / f"search_{name}.html").write_text(r.text[:400_000], encoding="utf-8")
                    res[name] = [r.status_code, len(parse(r.text)), len(web.parse_links(r.text))]
                except Exception as e:  # noqa: BLE001
                    res[name] = str(e)[:80]
            return res
        check("internet: engines", engines, soft=True)

        def page():
            return web.read_page("https://ru.wikipedia.org/wiki/Краков")[:200]
        check("internet: read page", page, soft=True)

        def headlines():
            from jarvis import news
            d = news.digest(n=3)
            if not d:
                raise AssertionError("пусто")
            return d[:600]
        check("internet: news", headlines, soft=True)

        def foreign_voices():
            import requests
            from jarvis.downloads import hf_url
            from jarvis.tts import FOREIGN, REPO
            res = {}
            for lang, (name, subp) in FOREIGN.items():
                r = requests.head(hf_url(REPO, f"{subp}/{name}.onnx.json"), allow_redirects=True, timeout=15)
                res[lang] = r.status_code
            if any(c != 200 for c in res.values()):
                raise AssertionError(res)
            return res
        check("tts: foreign voices", foreign_voices)

        def silero_voice():
            from jarvis import silero
            t0 = time.time()
            silero.install()
            v = silero.SileroVoice()
            audio, sr = v.synth("Добрый вечер, сэр. На улице минус 6 градусов.")
            v.stop()
            if audio is None or len(audio) < sr:
                raise AssertionError(v.error or "пусто")
            return {"секунд звука": round(len(audio) / sr, 1), "установка+синтез, с": round(time.time() - t0)}
        if getattr(sys, "frozen", False):  # только в собранном exe: проверяем именно то, что получит пользователь
            check("tts: silero", silero_voice, soft=True)

        def loopback():
            import threading
            from jarvis.livetr import loopback_frames
            stop, got = threading.Event(), []
            threading.Timer(1.0, stop.set).start()
            loopback_frames(stop, got.append)
            return {"кадров": len(got)}
        check("audio: loopback", loopback, soft=True)

    def audio_devices():
        from jarvis.audio import devices
        return {"in": [d["name"] for d in devices("in")], "out": [d["name"] for d in devices("out")]}
    check("audio devices", audio_devices)
    if "--no-models" not in argv:
        check("tts+stt", lambda: _voice_roundtrip(out))
    rep["ok"] = all(c["ok"] for c in rep["checks"].values())
    (out / "selftest.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0 if rep["ok"] else 1


class _FakeSensors:
    def __init__(self):
        import collections
        import math
        self.hist = {k: collections.deque(maxlen=60) for k in ("cpu", "gpu", "down", "up")}
        for i in range(60):
            self.hist["cpu"].append(30 + 25 * math.sin(i / 6))
            self.hist["gpu"].append(70 + 20 * math.sin(i / 4))
            self.hist["down"].append(abs(2e6 * math.sin(i / 5)))
        self.snapshot = {"cpu": 37, "cpu_temp": 58, "cpu_freq": 4.42, "cpu_cores": 16, "ram_used": 14.2, "ram_total": 32,
                         "ram_pct": 44, "down": 2.4e6, "up": 1.3e5, "ping": 23, "disk_free": 312, "disk_total": 931,
                         "disk_name": "C:",
                         "gpu": {"name": "RTX 5070 Ti", "load": 86, "temp": 67, "mem_used": 9.8, "mem_total": 16, "power": 240,
                                 "fan": 55}}

        class G:
            ok, name = True, "RTX 5070 Ti"
        self.gpu = G()

    def describe(self):
        return "Процессор 37 процентов, видеокарта 86 процентов, 67 градусов."


class _FakeMedia:
    ok = True
    info = {"title": "Back In Black", "artist": "AC/DC", "app": "Spotify", "playing": True, "pos": 83, "end": 255}


class _FakeChat:
    status = "ok"
    new_count = 2
    _spoken_until = "2026-01-01 00:00:00.000Z"
    messages = [{"who": "Кирилл", "group": "Пацаны", "text": "го в доту через 10 минут", "created": "2026-11-27 20:00:00.000Z"},
                {"who": "Макс", "group": "", "text": "скинь мод на гмод", "created": "2026-11-27 19:50:00.000Z"},
                {"who": "Мама", "group": "", "text": "ты поел?", "created": "2025-11-27 19:00:00.000Z"}]


def _hud(out: Path):
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
    from PySide6.QtWidgets import QApplication

    from jarvis.config import Config
    from jarvis.hud import style
    from jarvis.hud.manager import HudManager

    app = QApplication.instance() or QApplication(sys.argv)
    style.load_fonts()
    cfg = Config()
    hub = HudManager(cfg, None, _FakeSensors(), _FakeMedia(), _FakeChat())
    hub.state, hub.state_text = "listening", "Слушаю…"
    hub.show_message("Джарвис, как там система?", "Процессор загружен на 37 процентов, видеокарта на 86, температура 67 градусов, сэр.")
    hub.timers = lambda: [{"end": time.time() + 272, "total": 300, "label": ""},
                          {"end": time.time() + 1500, "total": 1800, "label": "проверить духовку"}]
    hub.mic_level = lambda: 0.55
    names = []
    for wid, w in hub.widgets.items():
        w.apply_scale(1.0)
        img = w.grab().toImage()
        p = out / f"widget_{wid}.png"
        img.save(str(p))
        names.append(f"{wid}:{img.width()}x{img.height()}")
    # общий вид на «игровом» фоне 1920×1080
    W, H = 1920, 1080
    canvas = QImage(W, H, QImage.Format.Format_ARGB32)
    p = QPainter(canvas)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0, QColor(40, 52, 40))
    g.setColorAt(0.5, QColor(70, 80, 70))
    g.setColorAt(1, QColor(25, 30, 35))
    p.fillRect(QRect(0, 0, W, H), g)
    for wid, w in hub.widgets.items():
        if not hub.widget_on(wid):
            continue
        fx, fy = w.default_pos
        w.apply_scale(1.0)
        p.drawImage(QPoint(int(fx * W), int(fy * H)), w.grab().toImage())
    p.end()
    canvas.save(str(out / "hud_preview.png"))
    # режим настройки
    hub.widgets["cpu"].set_edit(True)
    hub.widgets["cpu"].grab().toImage().save(str(out / "widget_cpu_edit.png"))
    hub.panel.refresh()
    hub.panel.adjustSize()
    hub.panel.grab().toImage().save(str(out / "edit_panel.png"))
    from jarvis.ui.settings import SettingsDialog  # noqa: F401 — проверяем, что модуль собирается
    app.processEvents()
    return names


def _voice_roundtrip(out: Path):
    import wave

    import numpy as np

    from jarvis import stt, tts
    from jarvis.config import Config

    cfg = Config()
    t = tts.TTS(cfg)
    t.load()
    audio, sr = t.synth("Джарвис, открой стим и поставь таймер на пять минут.")
    with wave.open(str(out / "tts.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(audio.tobytes())
    f = audio.astype(np.float32) / 32768.0
    n = int(len(f) * 16000 / sr)
    f16 = np.interp(np.linspace(0, len(f) - 1, n), np.arange(len(f)), f).astype(np.float32)
    cfg.set("stt_model", "tiny")
    cfg.set("stt_device", "cpu")
    s = stt.STT(cfg)
    s.load()
    t0 = time.time()
    text = s.transcribe(f16)
    took = time.time() - t0
    if not any(w in text.lower() for w in ("стим", "steam", "таймер", "минут", "открой")):
        raise AssertionError(f"распознано: {text!r}")
    return {"text": text, "stt_sec": round(took, 2), "tts_sec": round(len(audio) / sr, 2)}
