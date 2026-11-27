"""Глобальные горячие клавиши Windows (работают, даже когда открыта игра)."""
import time

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QWidget

from .. import log, winapi


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        try:
            et = bytes(event_type.data()) if hasattr(event_type, "data") else bytes(event_type)
            if et == b"windows_generic_MSG":
                hid = winapi.hotkey_id_from_msg(int(message))
                if hid is not None and hid in self.owner.names:
                    self.owner.fire(hid)
                    return True, 0
        except Exception:  # noqa: BLE001
            pass
        return False, 0


class _Host(QWidget):
    """Невидимое окно — получатель WM_HOTKEY (запасной путь, если фильтр не сработал)."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEvent(self, event_type, message):
        try:
            hid = winapi.hotkey_id_from_msg(int(message))
            if hid is not None and hid in self.owner.names:
                self.owner.fire(hid)
                return True, 0
        except Exception:  # noqa: BLE001
            pass
        return super().nativeEvent(event_type, message)


class Hotkeys(QObject):
    pressed = Signal(str)

    def __init__(self, app):
        super().__init__()
        self.names = {}
        self.failed = []
        self._last = {}
        self._host = _Host(self)         # невидимое окно-получатель сообщений WM_HOTKEY
        self._hwnd = int(self._host.winId())
        self._filter = _Filter(self)
        app.installNativeEventFilter(self._filter)

    def fire(self, hid):
        now = time.time()
        if now - self._last.get(hid, 0) < 0.3:
            return
        self._last[hid] = now
        self.pressed.emit(self.names[hid])

    def register(self, mapping: dict):
        """mapping: имя → «Ctrl+Alt+J»."""
        for hid in list(self.names):
            winapi.unregister_hotkey(self._hwnd, hid)
        self.names, self.failed = {}, []
        for i, (name, spec) in enumerate(mapping.items(), start=1):
            if not spec:
                continue
            if winapi.register_hotkey(self._hwnd, i, spec):
                self.names[i] = name
            else:
                self.failed.append(spec)
        if self.failed:
            log.get().warning("горячие клавиши заняты: %s", self.failed)
