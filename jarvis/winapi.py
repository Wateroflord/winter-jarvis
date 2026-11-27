"""Мелкие функции Windows через ctypes: горячие клавиши, клавиши мультимедиа, окна поверх всех."""
import ctypes
import os
import subprocess
import sys

from .paths import IS_WINDOWS

if IS_WINDOWS:
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
else:
    user32 = None

WM_HOTKEY = 0x0312
MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000

VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_STOP, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB2, 0xB3
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF


def parse_hotkey(s: str):
    """«Ctrl+Alt+J» → (модификаторы, код клавиши)."""
    mods, vk = 0, 0
    for part in (s or "").replace(" ", "").split("+"):
        p = part.lower()
        if p in MOD:
            mods |= MOD[p]
        elif len(p) == 1 and p.isalnum():
            vk = ord(p.upper())
        elif p.startswith("f") and p[1:].isdigit():
            vk = 0x6F + int(p[1:])
        elif p == "space":
            vk = 0x20
        elif p in ("pause", "break"):
            vk = 0x13
        elif p in ("`", "~", "tilde"):
            vk = 0xC0
    return mods, vk


def register_hotkey(hwnd: int, hid: int, spec: str) -> bool:
    if not IS_WINDOWS:
        return False
    mods, vk = parse_hotkey(spec)
    if not vk:
        return False
    user32.UnregisterHotKey(hwnd, hid)
    return bool(user32.RegisterHotKey(hwnd, hid, mods | MOD_NOREPEAT, vk))


def unregister_hotkey(hwnd: int, hid: int):
    if IS_WINDOWS:
        user32.UnregisterHotKey(hwnd, hid)


def hotkey_id_from_msg(message_ptr: int):
    """Из нативного сообщения Qt достаёт id горячей клавиши (или None)."""
    if not IS_WINDOWS:
        return None
    msg = wintypes.MSG.from_address(int(message_ptr))
    if msg.message == WM_HOTKEY:
        return int(msg.wParam)
    return None


def press_key(vk: int):
    if IS_WINDOWS:
        user32.keybd_event(vk, 0, 0, None)
        user32.keybd_event(vk, 0, 2, None)  # KEYEVENTF_KEYUP


def keep_on_top(hwnd: int):
    if IS_WINDOWS:
        # HWND_TOPMOST, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)


def lock_workstation():
    if IS_WINDOWS:
        user32.LockWorkStation()


def foreground_title() -> str:
    if not IS_WINDOWS:
        return ""
    h = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(h, buf, 512)
    return buf.value


def power(action: str):
    if not IS_WINDOWS:
        return
    flags = 0x08000000
    if action == "shutdown":
        subprocess.Popen(["shutdown", "/s", "/t", "5"], creationflags=flags)
    elif action == "restart":
        subprocess.Popen(["shutdown", "/r", "/t", "5"], creationflags=flags)
    elif action == "sleep":
        ctypes.WinDLL("powrprof").SetSuspendState(False, False, False)
    elif action == "lock":
        lock_workstation()


def open_target(target: str):
    """Запуск ярлыка, exe, URL, steam://… или shell:AppsFolder\\…"""
    if not IS_WINDOWS:
        import webbrowser
        webbrowser.open(target)
        return
    if target.lower().startswith("shell:"):
        subprocess.Popen(["explorer.exe", target], creationflags=0x08000000)
    else:
        os.startfile(target)  # noqa: S606


def set_autostart(enabled: bool, command: str):
    if not IS_WINDOWS:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                        winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, "Jarvis", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, "Jarvis")
            except FileNotFoundError:
                pass


def set_dpi_awareness():
    if IS_WINDOWS:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:  # noqa: BLE001
            pass


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
