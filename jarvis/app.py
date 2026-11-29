"""Запуск Джарвиса: окно HUD, трей, горячие клавиши, фоновые потоки."""
import json
import os
import sys
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import APP_TITLE, VERSION, gpu_pack, log, winapi
from .assistant import Assistant
from .config import Config
from .hud import style as hud_style
from .hud.manager import HudManager
from .media import NowPlaying
from .paths import IS_WINDOWS, resource, screenshots_dir
from .sensors import Sensors
from .ui.jobs import Jobs
from .winterchat import WinterChat

SERVER_NAME = "winter-jarvis-" + (os.environ.get("USERNAME") or os.environ.get("USER") or "user")
ERRORS = []


def _excepthook(tp, val, tb):
    text = "".join(traceback.format_exception(tp, val, tb))
    ERRORS.append(text)
    log.get().error("необработанная ошибка:\n%s", text)


class App(QObject):
    """QObject — чтобы сигналы из фоновых потоков выполнялись в главном потоке (окна можно трогать только там)."""

    def __init__(self, argv):
        qapp = QApplication.instance() or QApplication(argv)
        super().__init__()
        self.qapp = qapp
        self.qapp.setApplicationName("Jarvis")
        self.qapp.setApplicationDisplayName(APP_TITLE)
        self.qapp.setQuitOnLastWindowClosed(False)
        self.qapp.setWindowIcon(QIcon(str(resource("assets/icon/icon.png"))))
        self.settings_dlg = None
        self.gui_threads = []
        self._chat = None
        self.server = None
        self.hotkeys = None
        self.tray = None

    # --- один экземпляр -------------------------------------------------------------------------
    def already_running(self) -> bool:
        s = QLocalSocket()
        s.connectToServer(SERVER_NAME)
        if s.waitForConnected(400):
            s.write(b"show")
            s.flush()
            s.waitForBytesWritten(400)
            s.disconnectFromServer()
            return True
        QLocalServer.removeServer(SERVER_NAME)
        self.server = QLocalServer()
        self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._on_second_instance)
        return False

    def _on_second_instance(self):
        c = self.server.nextPendingConnection()
        if c is not None:
            c.waitForReadyRead(300)
            c.close()
        self.show_settings()

    # --- запуск ---------------------------------------------------------------------------------
    def start(self, show_welcome=True):
        log.setup().info("Джарвис %s запускается", VERSION)
        self.cfg = Config()
        hud_style.load_fonts()
        self.sensors = Sensors()
        self.sensors.start()
        self.media = NowPlaying()
        self.media.start()
        self.chat = WinterChat(self.cfg)
        self.chat.start()
        self.assistant = Assistant(self.cfg, self.sensors, self.media, self.chat)
        self.hud = HudManager(self.cfg, self.assistant, self.sensors, self.media, self.chat)
        self.jobs = Jobs()
        self.assistant.gui_action.connect(self.on_gui_action)
        from .ui.tray import Tray
        self.tray = Tray(self)
        self.tray.show()
        if IS_WINDOWS:
            from .ui.hotkeys import Hotkeys
            self.hotkeys = Hotkeys(self.qapp)
            self.hotkeys.pressed.connect(self.on_hotkey)
            self.register_hotkeys()
        self.cfg.on_change(self._on_cfg)
        self.assistant.start()
        from .remote import Remote
        self.remote = Remote(self.cfg, self.assistant.remote_command)
        self.remote.start()
        from .clips import ClipRecorder
        self.clips = ClipRecorder(self.cfg)
        from .dota_gsi import DotaClips
        self.dota_clips = DotaClips(self.cfg, lambda label: self.save_clip(label=label, auto=True))
        if self.cfg.get("f_clips") and IS_WINDOWS and "--smoke" not in sys.argv:
            self.clips.start()
            if (self.cfg.get("clips_dota") or "multi") != "off":
                self.dota_clips.start()
        from .presence import Presence
        self.presence = Presence(self.cfg)
        if "--smoke" not in sys.argv:
            self.presence.start()
        self._live = None
        if winapi.is_frozen() and "--smoke" not in sys.argv:
            try:
                winapi.set_autostart(bool(self.cfg.get("autostart")), f'"{sys.executable}" --autostart')
            except Exception as e:  # noqa: BLE001
                log.get().warning("autostart: %s", e)
        if (self.cfg.get("llm_pull_wanted") or self.cfg.get("llm_enabled")) and "--smoke" not in sys.argv:
            QTimer.singleShot(20000, self._resume_brain)
        if show_welcome and not self.cfg.get("welcome_shown"):
            self.cfg.set("welcome_shown", True)
            QTimer.singleShot(1500, self.show_welcome)

    def _on_cfg(self, key, _value):
        if key.startswith("hotkey_") or key in ("f_dictate", "f_clips"):
            self.register_hotkeys()
        if key in ("f_clips", "clips_dota") and getattr(self, "clips", None):
            if self.cfg.get("f_clips"):
                self.clips.start()
                if (self.cfg.get("clips_dota") or "multi") != "off":
                    self.dota_clips.start()
                else:
                    self.dota_clips.stop()
            else:
                self.clips.stop()
                self.dota_clips.stop()
        if key == "f_presence" and getattr(self, "presence", None):
            self.presence.poke()
        if key in ("clips_seconds", "clips_fps", "clips_audio", "clips_monitor") and self.cfg.get("f_clips") \
                and getattr(self, "clips", None):
            import threading
            threading.Thread(target=self.clips.restart, daemon=True).start()
        if key == "f_remote" and getattr(self, "remote", None):
            self.remote.poke()

    def register_hotkeys(self):
        if self.hotkeys is not None:
            self.hotkeys.register({"listen": self.cfg.get("hotkey_listen"), "hud": self.cfg.get("hotkey_hud"),
                                   "edit": self.cfg.get("hotkey_edit"), "mute": self.cfg.get("hotkey_mute"),
                                   "chat": self.cfg.get("hotkey_chat"), "ptt": self.cfg.get("hotkey_ptt"),
                                   "dictate": self.cfg.get("hotkey_dictate") if self.cfg.get("f_dictate", True) else "",
                                   "live": self.cfg.get("hotkey_live"),
                                   "clip": self.cfg.get("hotkey_clip") if self.cfg.get("f_clips") else ""})

    def on_hotkey(self, name):
        if name == "listen":
            self.assistant.listen_now()
        elif name == "hud":
            self.hud.toggle_visible()
        elif name == "edit":
            self.hud.toggle_edit()
        elif name == "mute":
            self.assistant.set_listening(not self.cfg.get("listening"))
        elif name == "chat":
            self.chat_window().toggle()
        elif name == "ptt":
            self.chat_window()  # окно должно существовать, чтобы принять текст
            self.assistant.ptt_start(winapi.parse_hotkey(self.cfg.get("hotkey_ptt"))[1])
        elif name == "live":
            self.set_live(not (self._live is not None and self._live.isVisible()))
        elif name == "dictate":
            self.assistant.dictate_start(winapi.parse_hotkey(self.cfg.get("hotkey_dictate"))[1])
        elif name == "clip":
            self.save_clip()

    # --- окна -----------------------------------------------------------------------------------
    def show_settings(self, tab=None):
        from .ui.settings import SettingsDialog
        if self.settings_dlg is None:
            self.settings_dlg = SettingsDialog(self)
        if tab:
            self.settings_dlg.open_tab(tab)
        self.settings_dlg.showNormal()
        self.settings_dlg.raise_()
        self.settings_dlg.activateWindow()

    def chat_window(self):
        if self._chat is None:
            from .ui.chat import ChatWindow
            self._chat = ChatWindow(self)
        return self._chat

    def show_chat(self):
        self.chat_window().open()

    def show_welcome(self):
        from .ui.settings import WelcomeDialog
        self._welcome = WelcomeDialog(self)
        self._welcome.show()
        self._welcome.raise_()

    def quit(self):
        try:
            self.hud.save_layout()
        except Exception:  # noqa: BLE001
            pass
        if self.tray:
            self.tray.hide()
        self.qapp.quit()

    # --- действия из ассистента -----------------------------------------------------------------
    def on_gui_action(self, kind, payload):
        import threading
        self.gui_threads.append(threading.current_thread() is threading.main_thread())
        del self.gui_threads[:-5]
        if kind == "screenshot":
            self.screenshot(bool((payload or {}).get("silent")))
        elif kind == "grab":
            self.grab_for_vision(payload)
        elif kind == "live":
            self.set_live(payload.get("on", True), payload.get("source") or "")
        elif kind == "hud":
            self.hud.handle_command(payload or {})
        elif kind == "settings":
            self.show_settings()
        elif kind == "chat":
            self.show_chat()
        elif kind == "notify" and self.tray:
            self.tray.notify(str(payload))
        elif kind == "clip":
            self.save_clip((payload or {}).get("chat", None))
        elif kind == "resume_brain":
            self.job("llm_pull").start()
        elif kind == "listening":
            on, delay = payload
            QTimer.singleShot(int(delay * 1000), lambda: self.assistant.set_listening(on, speak=False))

    def save_clip(self, chat_id=None, label="", auto=False):
        """Сохранить последние секунды экрана и (если включено) кинуть в Winter Chat. Работает в фоне.
        auto — авто-клип из Доты (label — «Тройное убийство»): в чат только если включено отдельно."""
        import threading

        from .clips import send_clip

        def work():
            note = self.assistant.gui_action.emit
            try:
                path = self.clips.save(label)
            except Exception as e:  # noqa: BLE001
                note("notify", f"Клип не сохранился: {e}")
                return
            if auto and not self.cfg.get("clips_dota_send"):
                note("notify", f"Авто-клип: {label}")
                return
            if not self.cfg.get("clips_send") and chat_id is None:
                note("notify", f"Клип сохранён: Видео → Jarvis Clips → {path.name}")
                return
            note("notify", "Клип сохранён, отправляю в Winter Chat…")
            try:
                target = (self.cfg.get("clips_chat_id") or "") if chat_id is None else chat_id
                where = send_clip(path, target)
                name = self.cfg.get("clips_chat_name") if chat_id is None else ""
                note("notify", f"Клип отправлен {('в «' + name + '»') if name else where}")
            except Exception as e:  # noqa: BLE001
                note("notify", f"Клип сохранён в Видео → Jarvis Clips, но не отправился: {e}")

        threading.Thread(target=work, name="clip-save", daemon=True).start()

    def set_live(self, on: bool, source: str = ""):
        """Окно перевода в реальном времени: включить/выключить (выключенное ничего не грузит)."""
        if on:
            if self._live is None:
                from .ui.live import LiveWindow
                self._live = LiveWindow(self)
            self._live.start(source)
        elif self._live is not None:
            self._live.stop()
        self.cfg.set("live_on", bool(on))

    def grab_for_vision(self, payload):
        """Снимок экрана для «посмотри на экран»: без HUD и окон Джарвиса, уменьшенный (меньше работы нейросети)."""
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QCursor
        wins = [self.settings_dlg, self._chat] + ([self._live] if payload.get("hide_live") else [])
        hidden = [w for w in wins if w is not None and w.isVisible()]
        for w in hidden:
            w.hide()
        self.hud.set_hidden_for_screenshot(True)

        def grab():
            try:
                reg = payload.get("region") or []
                if len(reg) == 4:
                    from PySide6.QtCore import QPoint
                    screen = QGuiApplication.screenAt(QPoint(reg[0] + reg[2] // 2, reg[1] + reg[3] // 2)) \
                        or QGuiApplication.primaryScreen()
                    g = screen.geometry()
                    img = screen.grabWindow(0, reg[0] - g.x(), reg[1] - g.y(), reg[2], reg[3]).toImage()
                else:
                    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
                    img = screen.grabWindow(0).toImage()
                if img.width() > 1600:
                    img = img.scaledToWidth(1600, Qt.TransformationMode.SmoothTransformation)
                data = QByteArray()
                buf = QBuffer(data)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                img.save(buf, "PNG")
                payload["box"]["png"] = bytes(data.data())
            except Exception as e:  # noqa: BLE001
                log.get().warning("grab: %s", e)
            finally:
                self.hud.set_hidden_for_screenshot(False)
                for w in hidden:
                    w.show()
                payload["event"].set()

        QTimer.singleShot(200, grab)

    def screenshot(self, silent=False):
        self.hud.set_hidden_for_screenshot(True)

        def grab():
            try:
                screen = QGuiApplication.screens()[min(int(self.cfg.get("hud_screen") or 0), len(QGuiApplication.screens()) - 1)]
                pix = screen.grabWindow(0)
                path = screenshots_dir() / f"Скриншот {datetime.now():%Y-%m-%d %H-%M-%S}.png"
                pix.save(str(path), "PNG")
                log.get().info("screenshot %s", path)
                if not silent:
                    self.assistant.reply("Скриншот сохранён в папку «Изображения», Jarvis.", followup=False)
            except Exception as e:  # noqa: BLE001
                log.get().warning("screenshot: %s", e)
                self.assistant.reply("Не получилось сделать скриншот.", followup=False)
            finally:
                self.hud.set_hidden_for_screenshot(False)

        QTimer.singleShot(180, grab)

    # --- фоновые задачи установки ---------------------------------------------------------------
    def job(self, name):
        return self.jobs.get(name, getattr(self, f"_job_{name}"))

    def _resume_brain(self):
        """Загрузку мозга прервали (обновление, перезагрузка ПК) — продолжаем сами."""
        def check():
            llm = self.assistant.llm
            if llm.installed() and llm.start(wait=30) and not llm.has_model():
                log.get().info("продолжаю загрузку мозга %s", self.cfg.get("llm_model"))
                return True
            if llm.has_model():
                self.cfg.set("llm_pull_wanted", False)
            return False

        import threading
        threading.Thread(target=lambda: check() and self.assistant.gui_action.emit("resume_brain", None), daemon=True).start()

    def _job_ollama_install(self, progress, cancel):
        self.cfg.set("llm_pull_wanted", True)
        llm = self.assistant.llm
        if not llm.installed():
            llm.install(progress, cancel)
        elif not llm.start(wait=30):
            raise RuntimeError("Ollama не запускается")
        model = self.cfg.get("llm_model")
        if not llm.has_model(model):
            llm.pull(model, lambda st, fr: progress(f"Скачиваю {model}: {st}", fr), cancel)
        self.assistant._llm_ok_at = 0
        self.cfg.set("llm_pull_wanted", False)
        self.assistant.say_only("Мозг установлен. Теперь я могу разговаривать.")
        return f"Мозг готов: {model}"

    def _job_llm_pull(self, progress, cancel):
        llm = self.assistant.llm
        if not llm.start(wait=30):
            raise RuntimeError("Ollama не запущена — сначала установи её")
        self.cfg.set("llm_pull_wanted", True)
        model = self.cfg.get("llm_model")
        llm.pull(model, lambda st, fr: progress(f"{model}: {st}", fr), cancel)
        self.cfg.set("llm_pull_wanted", False)
        self.assistant._llm_ok_at = 0
        self.assistant.say_only("Мозг скачан. Теперь я могу разговаривать.")
        return f"Модель {model} скачана"

    def _job_gpu_pack(self, progress, cancel):
        gpu_pack.install(progress, cancel)
        return self._job_stt_reload(progress, cancel)

    def _job_stt_reload(self, progress, cancel):  # noqa: ARG002
        a = self.assistant
        a.stt.load(lambda d, t: progress("Скачиваю модель распознавания", d / t if t else -1))
        a.ready_stt = True
        a._idle()
        dev = {"cuda": "видеокарте", "cpu": "процессоре"}.get(a.stt.device, a.stt.device)
        return f"Распознавание: {a.stt.loaded_name} на {dev}"

    def _job_silero(self, progress, cancel):
        from . import silero
        silero.install(progress, cancel)
        self.cfg.set("tts_engine", "silero")
        self.assistant.say_only("Новый голос установлен. Как вам?")
        return "Голос Silero установлен и выбран"

    def _job_tts_reload(self, progress, cancel):  # noqa: ARG002
        a = self.assistant
        a.tts.load(lambda d, t: progress("Скачиваю голос", d / t if t else -1))
        a.ready_tts = True
        a.say_only("Новый голос загружен.")
        return "Голос загружен"

    def run(self):
        return self.qapp.exec()


def main(argv):
    import threading
    sys.excepthook = _excepthook
    threading.excepthook = lambda a: _excepthook(a.exc_type, a.exc_value, a.exc_traceback)
    app = App(argv)
    if "--smoke" not in argv and app.already_running():
        return 0
    app.start(show_welcome="--smoke" not in argv)
    if "--smoke" in argv:
        i = argv.index("--smoke")
        secs = int(argv[i + 1]) if len(argv) > i + 1 else 20
        out = argv[i + 2] if len(argv) > i + 2 else "."
        QTimer.singleShot(secs * 1000, lambda: _smoke_finish(app, out))
    return app.run()


def _smoke_finish(app, out):
    """Проверка в CI: приложение запустилось, HUD нарисовался, ошибок нет."""
    os.makedirs(out, exist_ok=True)
    hotkey_ok = None
    if app.hotkeys is not None and app.hotkeys.names:
        # проверяем, что горячая клавиша доходит до Джарвиса: шлём то же сообщение, что и Windows
        import ctypes
        got = []
        app.hotkeys.pressed.connect(got.append)
        hid = next(i for i, n in app.hotkeys.names.items() if n == "listen")
        ctypes.windll.user32.PostMessageW(app.hotkeys._hwnd, 0x0312, hid, 0)
        for _ in range(20):
            app.qapp.processEvents()
            time.sleep(0.05)
        hotkey_ok = got == ["listen"]
        if not hotkey_ok:
            ERRORS.append(f"горячая клавиша не дошла: {got}")
    e2e = None
    try:
        # целиком: голос «Джарвис, сколько времени?» → микрофонная очередь → распознавание → команда → ответ
        a = app.assistant
        if a.ready_stt and a.ready_tts:
            import numpy as np
            audio, sr = a.tts.synth("Джарвис, сколько сейчас времени?")
            f = audio.astype(np.float32) / 32768.0
            n = int(len(f) * 16000 / sr)
            f16 = np.interp(np.linspace(0, len(f) - 1, n), np.arange(len(f)), f).astype(np.float32)
            replies = []
            a.replied.connect(replies.append)
            a.mic.phrases.put(f16)
            for _ in range(200):
                app.qapp.processEvents()
                if replies:
                    break
                time.sleep(0.05)
            e2e = {"heard": a.last_heard, "reply": replies[0] if replies else None}
            if not replies or not replies[0].startswith("Сейчас"):
                ERRORS.append(f"голосовая команда не сработала: {e2e}")
        else:
            e2e = "модели не успели загрузиться"
    except Exception:  # noqa: BLE001
        ERRORS.append(traceback.format_exc())
    gui_thread_ok = None
    try:
        # действие из фонового потока должно выполниться в главном (иначе окна падают)
        import threading
        seen = app.gui_threads
        seen.clear()
        th = threading.Thread(target=lambda: app.assistant.gui_action.emit("hud", {"action": "show"}))
        th.start()
        th.join()
        for _ in range(20):
            app.qapp.processEvents()
            time.sleep(0.03)
        gui_thread_ok = seen == [True]
        if not gui_thread_ok:
            ERRORS.append(f"действие из фонового потока выполнилось не в главном: {seen}")
        # пауза прослушивания туда и обратно
        app.assistant.set_listening(False, speak=False)
        app.qapp.processEvents()
        paused_state = app.assistant.state
        app.assistant.set_listening(True, speak=False)
        if paused_state != "paused":
            ERRORS.append(f"после «Не слушать» состояние {paused_state}")
        # окно настроек (вкладки «Основное» и «Микрофон»)
        app.show_settings()
        for _ in range(10):
            app.qapp.processEvents()
            time.sleep(0.03)
        app.settings_dlg.grab().save(os.path.join(out, "settings_main.png"), "PNG")
        app.settings_dlg.open_tab("Микрофон")
        for _ in range(10):
            app.qapp.processEvents()
            time.sleep(0.03)
        app.settings_dlg.grab().save(os.path.join(out, "settings_mic.png"), "PNG")
        app.assistant.memory.add("Меня зовут Тестер")
        app.settings_dlg.open_tab("Мозг")
        for _ in range(10):
            app.qapp.processEvents()
            time.sleep(0.03)
        app.settings_dlg.grab().save(os.path.join(out, "settings_brain.png"), "PNG")
        # Enter в поле настроек не должен «нажимать» кнопку прослушивания
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLineEdit as _LE
        was = app.cfg.get("listening")
        edit = next((e for e in app.settings_dlg.findChildren(_LE) if e.isVisible()), None)
        if edit is not None:
            edit.setFocus()
            QTest.keyClick(edit, _Qt.Key.Key_Return)
            app.qapp.processEvents()
            if app.cfg.get("listening") != was:
                ERRORS.append("Enter в поле настроек переключил прослушивание")
                app.assistant.set_listening(was, speak=False)
        for tab, fname in (("Возможности", "settings_features.png"), ("Сценарии", "settings_scenarios.png"),
                           ("Голос", "settings_voice.png")):
            app.settings_dlg.open_tab(tab)
            for _ in range(10):
                app.qapp.processEvents()
                time.sleep(0.03)
            app.settings_dlg.grab().save(os.path.join(out, fname), "PNG")
        # окно перевода в реальном времени (источник «звук ПК»: на CI звука нет — главное, что окно живое)
        app.set_live(True, "pc")
        app._live.line.emit("How are you doing today?", "Как у тебя дела сегодня?")
        for _ in range(20):
            app.qapp.processEvents()
            time.sleep(0.03)
        app._live.grab().save(os.path.join(out, "live_window.png"), "PNG")
        app.set_live(False)
        app.settings_dlg.open_tab("Память")
        for _ in range(10):
            app.qapp.processEvents()
            time.sleep(0.03)
        app.settings_dlg.grab().save(os.path.join(out, "settings_memory.png"), "PNG")
        app.settings_dlg.close()
        # снимок экрана для зрения — из фонового потока, как это делает мозг
        import threading as _t
        box = {}
        th = _t.Thread(target=lambda: box.setdefault("png", app.assistant.grab_screen()), daemon=True)
        th.start()
        for _ in range(300):
            app.qapp.processEvents()
            if not th.is_alive():
                break
            time.sleep(0.03)
        if len(box.get("png") or "") < 1000:
            ERRORS.append("снимок экрана для зрения не получился")
        app.hud._check_game()
        # чат: без Ollama должен честно сказать, что мозг не установлен, и не зависнуть
        chat = app.chat_window()
        chat.open()
        chat.send("Привет")
        for _ in range(300):
            app.qapp.processEvents()
            if not chat.busy:
                break
            time.sleep(0.05)
        chat_reply = chat.msgs[-1]["text"] if chat.msgs else ""
        if chat.busy or not chat_reply.startswith("⚠"):
            ERRORS.append(f"чат без мозга ответил странно: busy={chat.busy} {chat_reply!r}")
        chat.msgs = [
            {"role": "user", "text": "Какая погода завтра в Кракове?", "voice": True},
            {"role": "jarvis", "tools": ["смотрю погоду: Краков"],
             "text": "Завтра в Кракове **от −5° до +1°**, пасмурно, осадки 10%.\n\n- Утром: туман\n- Вечером: снег\n\n"
                     "Шарф не забудь, герой."},
            {"role": "user", "text": "напиши функцию на питоне, которая складывает два числа"},
            {"role": "jarvis", "tools": [], "text": "Держи:\n\n```python\ndef add(a, b):\n    return a + b\n```"},
        ]
        chat.render()
        for _ in range(10):
            app.qapp.processEvents()
            time.sleep(0.03)
        chat.grab().save(os.path.join(out, "chat.png"), "PNG")
        chat.hide()
    except Exception:  # noqa: BLE001
        ERRORS.append(traceback.format_exc())
    try:
        app.hud.show_message("Джарвис, как там система?", app.sensors.describe())
        app.qapp.processEvents()
        time.sleep(0.3)
        app.qapp.processEvents()
        pix = QGuiApplication.primaryScreen().grabWindow(0)
        pix.save(os.path.join(out, "hud_real.png"), "PNG")
        app.hud.set_edit(True)
        app.qapp.processEvents()
        time.sleep(0.3)
        app.qapp.processEvents()
        QGuiApplication.primaryScreen().grabWindow(0).save(os.path.join(out, "hud_real_edit.png"), "PNG")
        app.hud.set_edit(False)
    except Exception:  # noqa: BLE001
        ERRORS.append(traceback.format_exc())
    rep = {"errors": ERRORS, "state": app.assistant.state, "detail": app.assistant.detail,
           "widgets_visible": [w for w, x in app.hud.widgets.items() if x.isVisible()],
           "mic_error": app.assistant.mic.error, "sensors": bool(app.sensors.snapshot),
           "hotkeys_failed": app.hotkeys.failed if app.hotkeys else None, "hotkey_delivered": hotkey_ok, "voice_command": e2e, "gui_thread_ok": gui_thread_ok,
           "chat_reply": (app._chat.msgs[1]["text"] if app._chat and len(app._chat.msgs) > 1 else None),
           "vision_png_b64": len(box.get("png") or "") if "box" in dir() else None, "game_mode": app.hud.game,
           "fullscreen_app": list(winapi.fullscreen_app()),
           "media_ok": app.media.ok, "media": app.media.info, "apps": len(app.assistant.apps.index.entries),
           "stt": [app.assistant.stt.loaded_name, app.assistant.stt.device], "tts": app.assistant.tts.voice_name}
    with open(os.path.join(out, "smoke.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
    app.qapp.exit(1 if ERRORS else 0)
