"""Управление HUD: создаёт виджеты, хранит раскладку, режим настройки и панель с переключателями."""
import time

from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

from .. import winapi
from ..config import JsonStore
from . import widgets as W

PANEL_QSS = """
QWidget#panel { background: rgba(3, 16, 26, 235); border: 1px solid rgba(86, 214, 255, 170); }
QLabel { color: #cdf4ff; font-size: 13px; }
QLabel#title { color: #56d6ff; font-size: 15px; font-weight: 600; letter-spacing: 2px; }
QLabel#hint { color: rgba(205, 244, 255, 170); font-size: 12px; }
QCheckBox { color: #cdf4ff; font-size: 13px; spacing: 8px; padding: 3px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #56d6ff; background: rgba(86,214,255,20); }
QCheckBox::indicator:checked { background: #56d6ff; }
QPushButton { color: #cdf4ff; background: rgba(86,214,255,30); border: 1px solid rgba(86,214,255,160);
              padding: 7px 14px; font-size: 13px; }
QPushButton:hover { background: rgba(86,214,255,70); }
QPushButton#done { background: rgba(86,214,255,120); color: #02131e; font-weight: 600; }
QSlider::groove:horizontal { height: 4px; background: rgba(86,214,255,60); }
QSlider::handle:horizontal { width: 14px; margin: -6px 0; background: #56d6ff; }
"""


class EditPanel(QWidget):
    """Окно «Настройка HUD»: какие виджеты показывать, прозрачность, сброс."""

    def __init__(self, hub):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.hub = hub
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Настройка HUD")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box = QFrame()
        box.setObjectName("panel")
        outer.addWidget(box)
        self.setStyleSheet(PANEL_QSS)
        v = QVBoxLayout(box)
        v.setContentsMargins(18, 14, 18, 16)
        t = QLabel("НАСТРОЙКА HUD")
        t.setObjectName("title")
        v.addWidget(t)
        hint = QLabel("Перетаскивай виджеты мышкой · колёсико — размер · ✕ — скрыть")
        hint.setObjectName("hint")
        v.addWidget(hint)
        grid = QGridLayout()
        self.checks = {}
        for i, cls in enumerate(W.ALL):
            cb = QCheckBox(cls.title)
            cb.toggled.connect(lambda on, wid=cls.wid: self.hub.set_widget_on(wid, on))
            grid.addWidget(cb, i // 2, i % 2)
            self.checks[cls.wid] = cb
        v.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel("Прозрачность"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(25, 100)
        self.slider.valueChanged.connect(lambda x: self.hub.set_opacity(x / 100))
        row.addWidget(self.slider)
        v.addLayout(row)
        self.anim = QCheckBox("Анимации (вращение, пульсация)")
        self.anim.toggled.connect(lambda on: self.hub.cfg.set("hud_animations", on))
        v.addWidget(self.anim)
        btns = QHBoxLayout()
        reset = QPushButton("Сбросить расположение")
        reset.clicked.connect(self.hub.reset_layout)
        done = QPushButton("Готово")
        done.setObjectName("done")
        done.clicked.connect(lambda: self.hub.set_edit(False))
        btns.addWidget(reset)
        btns.addStretch(1)
        btns.addWidget(done)
        v.addLayout(btns)
        self._drag = None

    def refresh(self):
        for wid, cb in self.checks.items():
            cb.blockSignals(True)
            cb.setChecked(self.hub.widget_on(wid))
            cb.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setValue(int(self.hub.opacity * 100))
        self.slider.blockSignals(False)
        self.anim.blockSignals(True)
        self.anim.setChecked(bool(self.hub.cfg.get("hud_animations")))
        self.anim.blockSignals(False)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):
        self._drag = None


class HudManager(QObject):
    def __init__(self, cfg, assistant=None, sensors=None, media=None, chat=None):
        super().__init__()
        self.cfg = cfg
        self.assistant = assistant
        self.sensors = sensors
        self.media = media
        self.chat = chat
        self.store = JsonStore("hud.json")
        self.layout = self.store.load()
        self.edit = False
        self.game = False  # игровой режим: игра/видео на весь экран — остаются только выбранные виджеты
        self.visible = bool(cfg.get("hud_enabled"))
        self.t0 = time.time()
        # то, что показывают виджеты (обновляется сигналами ассистента)
        self.state, self.state_text = "loading", "Загрузка…"
        self.load_what, self.load_frac = "", 0.0
        self.dialog_heard, self.dialog_reply, self.dialog_at = "", "", 0.0
        self.dialog_raw = False
        self.widgets = {cls.wid: cls(self) for cls in W.ALL}
        self.panel = EditPanel(self)
        if assistant is not None:
            assistant.state_changed.connect(self._on_state)
            assistant.heard.connect(self._on_heard)
            assistant.heard_raw.connect(self._on_raw)
            assistant.replied.connect(self._on_reply)
            assistant.progress.connect(self._on_progress)
            assistant.timers_changed.connect(self._on_timers)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._animate)
        self._anim.start(33)
        self._data = QTimer(self)
        self._data.timeout.connect(self._refresh)
        self._data.start(1000)
        self._top = QTimer(self)
        self._top.timeout.connect(self._keep_on_top)
        self._top.start(2500)
        self._game_timer = QTimer(self)
        self._game_timer.timeout.connect(self._check_game)
        self._game_timer.start(2000)
        QGuiApplication.instance().screenAdded.connect(lambda _s: self.place_all())
        QGuiApplication.instance().screenRemoved.connect(lambda _s: self.place_all())
        self.place_all()
        if self.visible:
            self.show_all()

    # --- данные ---------------------------------------------------------------------------------
    @property
    def t(self):
        return time.time() - self.t0

    @property
    def opacity(self):
        return float(self.cfg.get("hud_opacity") or 1.0)

    def mic_level(self):
        a = self.assistant
        return a.mic.level if a is not None else 0.0

    def timers(self):
        a = self.assistant
        return list(a.timers) if a is not None else []

    def _on_state(self, st, text):
        self.state, self.state_text = st, text

    def _on_raw(self, text):
        if self.cfg.get("show_all_heard"):
            self.dialog_heard, self.dialog_reply, self.dialog_at, self.dialog_raw = text, "", time.time(), True

    def _on_heard(self, text):
        self.dialog_heard, self.dialog_reply, self.dialog_at, self.dialog_raw = text, "", time.time(), False

    def _on_reply(self, text):
        self.dialog_reply, self.dialog_at, self.dialog_raw = text, time.time(), False

    def _on_timers(self):
        self.widgets["timers"].update()

    def _on_progress(self, what, frac):
        self.load_what, self.load_frac = what, frac

    def show_message(self, heard, reply):
        self.dialog_heard, self.dialog_reply, self.dialog_at, self.dialog_raw = heard, reply, time.time(), False

    # --- таймеры перерисовки --------------------------------------------------------------------
    def _animate(self):
        anim = bool(self.cfg.get("hud_animations"))
        for w in self.widgets.values():
            if w.isVisible() and (w.edit or (w.animated and (anim or w.wid in ("clock", "dialog")))):
                w.update()

    def _refresh(self):
        for w in self.widgets.values():
            if w.isVisible() and not w.animated:
                w.update()

    def _keep_on_top(self):
        if not winapi.IS_WINDOWS:
            return
        for w in self.widgets.values():
            if w.isVisible():
                winapi.keep_on_top(int(w.winId()))

    # --- раскладка ------------------------------------------------------------------------------
    def screen_geo(self):
        screens = QGuiApplication.screens()
        idx = int(self.cfg.get("hud_screen") or 0)
        s = screens[idx] if 0 <= idx < len(screens) else QGuiApplication.primaryScreen()
        return s.geometry()

    def default_scale(self):
        return max(0.6, min(2.2, self.screen_geo().height() / 1080))

    def widget_on(self, wid):
        conf = self.layout.get(wid) or {}
        cls = self.widgets[wid].__class__
        return bool(conf.get("on", cls.default_on))

    def shown(self, wid):
        """Показывать ли виджет сейчас (с учётом игрового режима)."""
        if not self.widget_on(wid):
            return False
        if self.game and not self.edit:
            return wid in (self.cfg.get("game_widgets") or [])
        return True

    def _check_game(self):
        if not self.cfg.get("game_mode", True) or self.edit:
            self.set_game(False)
            return
        try:
            full, exe = winapi.fullscreen_app()
        except Exception:  # noqa: BLE001
            return
        self.set_game(winapi.is_game_window(full, exe))

    def set_game(self, on: bool):
        on = bool(on)
        if on == self.game:
            return
        self.game = on
        if self.visible and not self.edit:
            self.show_all()

    def place_all(self):
        g = self.screen_geo()
        for wid, w in self.widgets.items():
            conf = self.layout.get(wid) or {}
            w.apply_scale(conf.get("scale", self.default_scale()))
            fx, fy = conf.get("x", w.default_pos[0]), conf.get("y", w.default_pos[1])
            x = int(g.x() + fx * g.width())
            y = int(g.y() + fy * g.height())
            x = max(g.x(), min(x, g.x() + g.width() - w.width()))
            y = max(g.y(), min(y, g.y() + g.height() - w.height()))
            w.move(QPoint(x, y))

    def save_layout(self):
        g = self.screen_geo()
        for wid, w in self.widgets.items():
            conf = self.layout.setdefault(wid, {})
            conf["x"] = round((w.x() - g.x()) / max(1, g.width()), 4)
            conf["y"] = round((w.y() - g.y()) / max(1, g.height()), 4)
            conf["scale"] = round(w.scale, 2)
            conf.setdefault("on", w.default_on)
        self.store.save(self.layout)

    def reset_layout(self):
        self.layout = {wid: {"on": self.layout.get(wid, {}).get("on", w.default_on)} for wid, w in self.widgets.items()}
        self.store.save(self.layout)
        self.place_all()
        self.show_all()

    # --- показ ----------------------------------------------------------------------------------
    def show_all(self):
        self.visible = True
        for wid, w in self.widgets.items():
            if self.shown(wid):
                w.show()
            else:
                w.hide()
        self._keep_on_top()

    def hide_all(self):
        self.visible = False
        for w in self.widgets.values():
            w.hide()

    def set_visible(self, on: bool):
        self.cfg.set("hud_enabled", bool(on))
        if on:
            self.show_all()
        else:
            if self.edit:
                self.set_edit(False)
            self.hide_all()

    def toggle_visible(self):
        self.set_visible(not self.visible)

    def set_widget_on(self, wid, on):
        self.layout.setdefault(wid, {})["on"] = bool(on)
        self.save_layout()
        w = self.widgets.get(wid)
        if w is not None:
            if on and (self.edit or (self.visible and self.shown(wid))):
                w.show()
            else:
                w.hide()
        self.panel.refresh()

    def set_opacity(self, v):
        self.cfg.set("hud_opacity", max(0.25, min(1.0, float(v))))
        for w in self.widgets.values():
            w.update()

    def set_edit(self, on: bool):
        self.edit = bool(on)
        if self.edit and not self.visible:
            self.show_all()
        for w in self.widgets.values():
            w.set_edit(self.edit)
        if self.edit:
            self.panel.refresh()
            self.panel.adjustSize()
            g = self.screen_geo()
            self.panel.move(g.x() + (g.width() - self.panel.width()) // 2, g.y() + int(g.height() * 0.12))
            self.panel.show()
            self.panel.raise_()
            self.panel.activateWindow()
        else:
            self.panel.hide()
            self.save_layout()
            if not self.cfg.get("hud_enabled"):
                self.hide_all()

    def toggle_edit(self):
        self.set_edit(not self.edit)

    def handle_command(self, args: dict):
        act = args.get("action")
        if act == "edit":
            self.set_edit(True)
        elif act == "show":
            self.set_visible(True)
        elif act == "hide":
            self.set_visible(False)
        elif act == "widget":
            self.set_widget_on(args["widget"], args.get("show", True))
            if args.get("show") and not self.visible:
                self.set_visible(True)

    def set_hidden_for_screenshot(self, hidden: bool):
        for wid, w in self.widgets.items():
            if hidden:
                w.setVisible(False)
            elif self.visible and self.shown(wid):
                w.setVisible(True)
