"""Действия на компьютере: программы, громкость, музыка, поиск, питание."""
import os
import re
import urllib.parse
import webbrowser

from . import log, winapi
from .apps_index import AppIndex, running_processes, similarity, ALIASES
from .paths import IS_WINDOWS
from .text import normalize


# --- Громкость --------------------------------------------------------------------------------------

def _endpoint():
    """IAudioEndpointVolume колонок по умолчанию (pycaw)."""
    from pycaw.pycaw import AudioUtilities
    dev = AudioUtilities.GetSpeakers()
    ev = getattr(dev, "EndpointVolume", None)
    if ev is not None:
        return ev
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def _com(fn):
    """pycaw работает через COM: в фоновом потоке его нужно инициализировать."""
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:  # noqa: BLE001
        pass
    try:
        return fn()
    finally:
        try:
            import comtypes
            comtypes.CoUninitialize()
        except Exception:  # noqa: BLE001
            pass


def get_volume():
    if not IS_WINDOWS:
        return None
    try:
        return _com(lambda: round(_endpoint().GetMasterVolumeLevelScalar() * 100))
    except Exception as e:  # noqa: BLE001
        log.get().warning("get volume: %s", e)
        return None


def set_volume(level: int) -> int:
    level = max(0, min(100, int(level)))
    try:
        def do():
            ev = _endpoint()
            ev.SetMute(0, None)
            ev.SetMasterVolumeLevelScalar(level / 100.0, None)
        _com(do)
    except Exception as e:  # noqa: BLE001
        log.get().warning("set volume (pycaw): %s — шагами клавиш", e)
        for _ in range(50):
            winapi.press_key(winapi.VK_VOLUME_DOWN)
        for _ in range(level // 2):
            winapi.press_key(winapi.VK_VOLUME_UP)
    return level


def change_volume(delta: int) -> int | None:
    cur = get_volume()
    if cur is None:
        key = winapi.VK_VOLUME_UP if delta > 0 else winapi.VK_VOLUME_DOWN
        for _ in range(max(1, abs(delta) // 2)):
            winapi.press_key(key)
        return None
    return set_volume(cur + delta)


_ducked = {}  # pid → громкость приложения до приглушения


def duck(on: bool, level: float = 0.25):
    """Приглушить звук других программ (игра, видео), пока говорит переозвучка, и вернуть обратно."""
    def do():
        from pycaw.pycaw import AudioUtilities
        me = os.getpid()
        for ses in AudioUtilities.GetAllSessions():
            p = ses.Process
            if p is None or p.pid == me:
                continue
            vol = ses.SimpleAudioVolume
            if on and p.pid not in _ducked:
                _ducked[p.pid] = vol.GetMasterVolume()
                vol.SetMasterVolume(_ducked[p.pid] * level, None)
            elif not on and p.pid in _ducked:
                vol.SetMasterVolume(_ducked.pop(p.pid), None)
        if not on:
            _ducked.clear()
    try:
        _com(do)
    except Exception as e:  # noqa: BLE001
        log.get().info("приглушение: %s", e)


def set_mute(mute: bool):
    try:
        _com(lambda: _endpoint().SetMute(1 if mute else 0, None))
    except Exception:  # noqa: BLE001
        winapi.press_key(winapi.VK_VOLUME_MUTE)


# --- Музыка ---------------------------------------------------------------------------------------

def media_key(action: str):
    vk = {"play": winapi.VK_MEDIA_PLAY_PAUSE, "pause": winapi.VK_MEDIA_PLAY_PAUSE, "toggle": winapi.VK_MEDIA_PLAY_PAUSE,
          "next": winapi.VK_MEDIA_NEXT, "prev": winapi.VK_MEDIA_PREV, "stop": winapi.VK_MEDIA_STOP}.get(action)
    if vk:
        winapi.press_key(vk)


# --- Программы ------------------------------------------------------------------------------------

class Apps:
    def __init__(self):
        self.index = AppIndex()
        self.index.refresh_async()

    def open(self, spoken: str):
        """→ (успех, что сказать)."""
        entry, score = self.index.find(spoken)
        if entry is not None and entry.kind == "missing":
            return False, f"Не нашёл {entry.name} на этом компьютере."
        if entry is None or score < 0.72:
            if not self.index.ready:
                return False, "Секунду, я ещё изучаю список программ. Попробуйте через пару секунд."
            return False, f"Не нашёл программу «{spoken}»."
        try:
            winapi.open_target(entry.target)
        except Exception as e:  # noqa: BLE001
            log.get().warning("open %s: %s", entry.target, e)
            return False, f"Не получилось открыть {entry.name}."
        return True, entry.name

    def close(self, spoken: str):
        q = normalize(spoken)
        target = ALIASES.get(q, spoken)
        entry, es = self.index.find(spoken)
        # Игра Steam: закрываем всё, что запущено из её папки (exe у игр часто называется не как игра).
        if entry is not None and entry.folder and es >= 0.72:
            n = _kill_in_folder(entry.folder)
            if n:
                log.get().info("close %s: %d процессов из %s", entry.name, n, entry.folder)
                return True, entry.name
        procs = running_processes()
        best, score = None, 0.0
        names = [target, spoken] + ([entry.process, entry.name] if entry is not None and es >= 0.72 else [])
        for pname in procs:
            for n in names:
                if not n:
                    continue
                s = max(similarity(n, pname), similarity(pname, n))
                if s > score:
                    best, score = pname, s
        if not best or score < 0.78:
            log.get().info("close %r: не нашёл (лучшее %s %.2f)", spoken, best, score)
            return False, f"Не нашёл запущенную программу «{spoken}»."
        n = 0
        for p in procs[best]:
            try:
                p.terminate()
                n += 1
            except Exception:  # noqa: BLE001
                pass
        log.get().info("close %r → %s (%.2f), процессов %d", spoken, best, score, n)
        return n > 0, best


def _kill_in_folder(folder: str) -> int:
    import psutil
    folder = os.path.normcase(os.path.abspath(folder))
    n = 0
    for p in psutil.process_iter(["exe", "name"]):
        try:
            exe = p.info.get("exe") or ""
            if exe and os.path.normcase(exe).startswith(folder + os.sep):
                p.terminate()
                n += 1
        except Exception:  # noqa: BLE001
            continue
    return n


FOLDERS = {
    "загрузки": "Downloads", "завантаження": "Downloads", "загрузок": "Downloads", "документы": "Documents",
    "документи": "Documents", "рабочий стол": "Desktop", "робочий стіл": "Desktop", "изображения": "Pictures",
    "картинки": "Pictures", "фото": "Pictures", "скриншоты": "Pictures/Jarvis", "музыка": "Music", "музыку": "Music",
    "видео": "Videos", "відео": "Videos",
}


def open_folder(name: str):
    """«загрузки», «документы» … или путь к папке. → (успех, что сказать)."""
    n = normalize(name)
    n = re.sub(r"^(папку|папка|теку|каталог)\s+", "", n)
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    path = None
    for k, sub in FOLDERS.items():
        if n.startswith(k):
            path = os.path.join(home, *sub.split("/"))
            break
    if path is None and (os.path.isabs(name.strip()) or re.match(r"^[a-zA-Z]:", name.strip())):
        path = name.strip()
    if path is None:
        m = re.match(r"^(диск|диска)\s+([a-zа-я])$", n)
        if m:
            letter = {"с": "C", "д": "D", "е": "E", "ф": "F"}.get(m.group(2), m.group(2).upper())
            path = f"{letter}:\\"
    if not path or not os.path.exists(path):
        return False, f"Не нашёл папку «{name}»."
    winapi.open_target(path)
    return True, os.path.basename(path.rstrip("/\\")) or path


def web_search(query: str, site: str = "google"):
    q = urllib.parse.quote_plus(query)
    url = f"https://www.youtube.com/results?search_query={q}" if site == "youtube" else f"https://www.google.com/search?q={q}"
    webbrowser.open(url)
