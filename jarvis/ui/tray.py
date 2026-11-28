"""Значок в трее (возле часов Windows) с меню."""
from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..paths import resource
from .theme import QSS


class Tray(QSystemTrayIcon):
    sync = Signal()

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
        self.a_chat = QAction(f"Чат с Джарвисом  ({cfg.get('hotkey_chat')})")
        self.a_chat.triggered.connect(lambda: ctx.show_chat())
        self.a_settings = QAction("Настройки…")
        self.a_settings.triggered.connect(lambda: ctx.show_settings())
        self.a_mute = QAction(f"Не слушать (пауза)  ({cfg.get('hotkey_mute')})")
        self.a_mute.setCheckable(True)
        self.a_mute.setChecked(not cfg.get("listening"))
        self.a_mute.toggled.connect(lambda on: ctx.assistant.set_listening(not on) if bool(cfg.get("listening")) == on else None)
        self.sync.connect(self._sync_mute)
        cfg.on_change(lambda k, v: self.sync.emit() if k == "listening" else None)
        self.a_quit = QAction("Выход")
        self.a_quit.triggered.connect(ctx.quit)
        for a in (self.a_chat, self.a_listen, self.a_hud, self.a_edit, self.a_settings):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_mute)
        m.addSeparator()
        m.addAction(self.a_quit)
        self.menu = m
        self.setContextMenu(m)
        self.setToolTip("Джарвис")
        self.activated.connect(self._activated)
        ctx.assistant.state_changed.connect(self._on_state)

    def _on_state(self, _st, text):
        self.setToolTip(f"Джарвис — {text}")

    def _sync_mute(self):
        self.a_mute.blockSignals(True)
        self.a_mute.setChecked(not self.ctx.cfg.get("listening"))
        self.a_mute.blockSignals(False)

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.ctx.show_settings()

    def notify(self, text):
        if self.supportsMessages():
            self.showMessage("Джарвис", text, self.icon(), 6000)
