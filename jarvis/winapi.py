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
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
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


def key_down(vk: int) -> bool:
    """Зажата ли клавиша прямо сейчас (для «держи и говори»)."""
    if not IS_WINDOWS or not vk:
        return False
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def type_text(text: str):
    """Печатает текст в активное окно (любой язык, через Unicode-ввод)."""
    if not IS_WINDOWS:
        return
    KEYEVENTF_UNICODE, KEYEVENTF_KEYUP = 0x0004, 0x0002
    for ch in text:
        if ch == "\n":
            press_key(0x0D)
            continue
        codes = ch.encode("utf-16-le")
        for i in range(0, len(codes), 2):
            code = int.from_bytes(codes[i:i + 2], "little")
            arr = (_INPUT * 2)()
            for j, flags in enumerate((KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)):
                arr[j].type = 1
                arr[j].u.ki = _KEYBDINPUT(0, code, flags, 0, 0)
            user32.SendInput(2, arr, ctypes.sizeof(_INPUT))


def foreground_pid() -> int:
    if not IS_WINDOWS:
        return 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return int(pid.value)


def window(action: str) -> bool:
    """Действия с активным окном: minimize / maximize / restore / close; show_desktop — свернуть всё."""
    if not IS_WINDOWS:
        return False
    if action in ("show_desktop", "minimize_all"):
        VK_LWIN, VK_D = 0x5B, 0x44
        user32.keybd_event(VK_LWIN, 0, 0, None)
        user32.keybd_event(VK_D, 0, 0, None)
        user32.keybd_event(VK_D, 0, 2, None)
        user32.keybd_event(VK_LWIN, 0, 2, None)
        return True
    h = user32.GetForegroundWindow()
    if not h:
        return False
    if action == "minimize":
        user32.ShowWindow(h, 6)   # SW_MINIMIZE
    elif action == "maximize":
        user32.ShowWindow(h, 3)   # SW_MAXIMIZE
    elif action == "restore":
        user32.ShowWindow(h, 9)   # SW_RESTORE
    elif action == "close":
        user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE — как крестик, программа может спросить «сохранить?»
    else:
        return False
    return True


def shutdown_in(seconds: int):
    if IS_WINDOWS:
        subprocess.Popen(["shutdown", "/s", "/t", str(int(seconds))], creationflags=0x08000000)


def cancel_shutdown():
    if IS_WINDOWS:
        subprocess.Popen(["shutdown", "/a"], creationflags=0x08000000)


def wait_modifiers_released(timeout: float = 3.0):
    """Ждём, пока отпустят Ctrl/Alt/Shift/Win — иначе печать превратится в сочетания клавиш."""
    import time
    end = time.time() + timeout
    while time.time() < end and any(key_down(vk) for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        time.sleep(0.03)


_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def fullscreen_app():
    """(активное окно занимает весь монитор, путь к exe процесса) — для игрового режима."""
    if not IS_WINDOWS:
        return False, ""
    from ctypes import wintypes as wt

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = wt.HANDLE
    user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MONITORINFO)]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False, ""
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls, 64)
    if cls.value in _SHELL_CLASSES:
        return False, ""
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False, ""
    mon = user32.MonitorFromWindow(hwnd, 2)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return False, ""
    m = mi.rcMonitor
    full = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    exe = ""
    try:
        import psutil
        exe = psutil.Process(foreground_pid()).exe()
    except Exception:  # noqa: BLE001
        pass
    return full, exe


def is_game_window(full: bool, exe: str, own_pid: int = 0) -> bool:
    """Игра или видео на весь экран, либо любая игра из Steam (даже в окне)."""
    low = (exe or "").lower().replace("/", "\\")
    name = low.rsplit("\\", 1)[-1]
    if name in ("explorer.exe", "jarvis.exe", "python.exe", "pythonw.exe", "winter_hub.exe", "searchhost.exe",
                "shellexperiencehost.exe", "startmenuexperiencehost.exe", "lockapp.exe"):
        return False
    return full or "\\steamapps\\common\\" in low
