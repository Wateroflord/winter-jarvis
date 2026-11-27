"""Значок в трее (возле часов Windows) с меню."""
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..paths import resource
from .theme import QSS


class Tray(QSystemTrayIcon):
    def __init__(self, ctx):
        super().__init__(QIcon(str(resource("assets/icon/icon.png"))))
        self.ctx = ctx
        cfg = ctx.cfg
        m = QMenu()
        m.setStyleSheet(QSS)
        self.a_listen = QAction(f"Слушать команду  ({cfg.get('hotkey_listen')})")
        self.a_listen.triggered.connect(ctx.assistant.listen_now)
        self.a_hud = QAction(f"Показать / скрыть HUD  ({cfg.get('hotkey_hud')})")
        self.a_hud.triggered.connect(ctx.hud.toggle_visible)
        self.a_edit = QAction(f"Настроить HUD  ({cfg.get('hotkey_edit')})")
        self.a_edit.triggered.connect(ctx.hud.toggle_edit)
        self.a_settings = QAction("Настройки…")
        self.a_settings.triggered.connect(lambda: ctx.show_settings())
        self.a_mute = QAction("Не слушать (пауза)")
        self.a_mute.setCheckable(True)
        self.a_mute.toggled.connect(lambda on: cfg.set("wake_enabled", not on))
        self.a_quit = QAction("Выход")
        self.a_quit.triggered.connect(ctx.quit)
        for a in (self.a_listen, self.a_hud, self.a_edit, self.a_settings):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_mute)
        m.addSeparator()
        m.addAction(self.a_quit)
        self.menu = m
        self.setContextMenu(m)
        self.setToolTip("Джарвис")
        self.activated.connect(self._activated)
        ctx.assistant.state_changed.connect(lambda st, text: self.setToolTip(f"Джарвис — {text}"))

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.ctx.show_settings()

    def notify(self, text):
        if self.supportsMessages():
            self.showMessage("Джарвис", text, self.icon(), 6000)
