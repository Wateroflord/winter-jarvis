"""Поиск программ, игр и сайтов по названию, сказанному голосом («дискорд», «стим», «бг три»).

Источники на Windows: меню «Пуск» (Get-StartApps и ярлыки), игры Steam, встроенные программы Windows.
"""
import difflib
import os
import re
import subprocess
import threading
from dataclasses import dataclass

from . import log
from .paths import IS_WINDOWS
from .text import normalize, parse_number_at

_TR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "є": "ye", "ж": "zh", "з": "z",
    "и": "i", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def translit(s: str) -> str:
    return "".join(_TR.get(ch, ch) for ch in s.lower())


def numbers_to_digits(s: str) -> str:
    toks = normalize(s).split()
    out, i = [], 0
    while i < len(toks):
        v, n = parse_number_at(toks, i)
        if v is not None and n and not re.fullmatch(r"\d+", toks[i]) and toks[i] not in ("раз", "пол", "пів"):
            out.append(str(int(v)) if float(v).is_integer() else str(v))
            i += n
        else:
            out.append(toks[i])
            i += 1
    return " ".join(out)


_ROMAN = {" ii": " 2", " iii": " 3", " iv": " 4", " v": " 5", " vi": " 6"}


def key(s: str) -> str:
    """Упрощённое «звучание» названия, одинаковое для кириллицы и латиницы."""
    s = " " + translit(numbers_to_digits(s)) + " "
    for r, d in _ROMAN.items():
        s = s.replace(r + " ", d + " ")
    s = re.sub(r"[^a-z0-9 ]", "", s)
    reps = [("sch", "sh"), ("tch", "ch"), ("ph", "f"), ("th", "t"), ("ck", "k"), ("qu", "kv"), ("x", "ks"),
            ("w", "v"), ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "au"), ("ce", "se"), ("ci", "si"),
            ("cy", "si"), ("ch", "4"), ("c", "k"), ("4", "ch"), ("y", "i"), ("j", "dzh"), ("dzhdzh", "dzh"),
            ("ey", "ei"), ("kh", "h"), ("gh", "g")]
    for a, b in reps:
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)
    s = re.sub(r"(?<=[a-z])e\b", "", s)  # немая e на конце: chrome → chrom, steame → steam
    return re.sub(r"\s+", " ", s).strip()


def similarity(query: str, name: str) -> float:
    q, n = key(query), key(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    qs, ns = q.replace(" ", ""), n.replace(" ", "")
    r = difflib.SequenceMatcher(None, qs, ns).ratio()
    # «стим» ~ «Steam», «бг 3» ~ «Baldur's Gate 3» (сокращения) — по словам
    words = n.split()
    for w in words:
        if len(w) >= 3:
            r = max(r, difflib.SequenceMatcher(None, qs, w).ratio() * (0.92 if len(words) > 1 else 1.0))
    if len(qs) >= 4 and qs in ns:
        r = max(r, 0.86)
    if len(ns) >= 4 and ns in qs:
        r = max(r, 0.84)
    initials = "".join(w[0] for w in words if w and not w.isdigit()) + "".join(w for w in words if w.isdigit())
    if len(qs) >= 2 and qs == initials:
        r = max(r, 0.9)
    return r


@dataclass
class AppEntry:
    name: str
    target: str  # что запускать: путь, URL или shell:AppsFolder\…
    kind: str = "app"  # app / game / site / builtin
    process: str = ""  # имя процесса для «закрой …»
    folder: str = ""   # папка игры (Steam) — чтобы закрыть её процессы


# Как люди называют программы голосом → как они называются в системе.
ALIASES = {
    "стим": "Steam", "стимчик": "Steam", "steam": "Steam",
    "дискорд": "Discord", "дс": "Discord", "диск": "Discord",
    "телеграм": "Telegram", "телега": "Telegram", "телегу": "Telegram", "тг": "Telegram",
    "хром": "Google Chrome", "гугл хром": "Google Chrome", "chrome": "Google Chrome",
    "опера": "Opera", "опера gx": "Opera GX", "оперу": "Opera", "яндекс браузер": "Yandex",
    "фаерфокс": "Firefox", "мозилла": "Firefox", "эдж": "Microsoft Edge", "edge": "Microsoft Edge",
    "спотифай": "Spotify", "спотик": "Spotify", "ватсап": "WhatsApp", "вотсап": "WhatsApp", "вайбер": "Viber",
    "обс": "OBS Studio", "obs": "OBS Studio", "юнити": "Unity Hub", "юнити хаб": "Unity Hub", "unity": "Unity Hub",
    "роблокс студио": "Roblox Studio", "роблокс студия": "Roblox Studio", "студио": "Roblox Studio",
    "роблокс": "Roblox Player", "майнкрафт": "Minecraft", "майн": "Minecraft",
    "дота": "Dota 2", "доту": "Dota 2", "дотку": "Dota 2", "кс": "Counter-Strike 2", "контра": "Counter-Strike 2",
    "контру": "Counter-Strike 2", "кс2": "Counter-Strike 2", "бг": "Baldur's Gate 3", "бг3": "Baldur's Gate 3",
    "бг 3": "Baldur's Gate 3", "балдур": "Baldur's Gate 3", "балдурс гейт": "Baldur's Gate 3",
    "хойка": "Hearts of Iron IV", "хойку": "Hearts of Iron IV", "хои": "Hearts of Iron IV", "хоі": "Hearts of Iron IV",
    "герои": "Heroes of Might and Magic", "героев": "Heroes of Might and Magic", "герои 3": "Heroes of Might and Magic 3",
    "гмод": "Garry's Mod", "гаррис мод": "Garry's Mod", "гарис мод": "Garry's Mod",
    "винтер хаб": "Winter Hub", "хаб": "Winter Hub", "винтер чат": "Winter Chat", "винтер впн": "Winter VPN",
    "кбжу": "KBJU Tracker", "кбжу трекер": "KBJU Tracker", "дота драфт": "Dota Draft",
    "асепрайт": "Aseprite", "aseprite": "Aseprite", "фотошоп": "Photoshop", "блендер": "Blender",
    "вс код": "Visual Studio Code", "вскод": "Visual Studio Code", "визуал студио": "Visual Studio",
    "эпик": "Epic Games Launcher", "эпик геймс": "Epic Games Launcher", "гог": "GOG Galaxy",
    "ворд": "Word", "эксель": "Excel", "повер поинт": "PowerPoint", "аутлук": "Outlook",
    "клод": "Claude", "claude": "Claude", "оллама": "Ollama",
}

BUILTINS = [
    AppEntry("Блокнот", "notepad.exe", "builtin", "notepad"),
    AppEntry("Калькулятор", "calc.exe", "builtin", "calculatorapp"),
    AppEntry("Проводник", "explorer.exe", "builtin"),
    AppEntry("Диспетчер задач", "taskmgr.exe", "builtin", "taskmgr"),
    AppEntry("Параметры Windows", "ms-settings:", "builtin", "systemsettings"),
    AppEntry("Панель управления", "control.exe", "builtin"),
    AppEntry("Командная строка", "cmd.exe", "builtin", "cmd"),
    AppEntry("Paint", "mspaint.exe", "builtin", "mspaint"),
    AppEntry("Ножницы", "snippingtool.exe", "builtin", "snippingtool"),
    AppEntry("Корзина", "shell:RecycleBinFolder", "builtin"),
    AppEntry("Загрузки", "shell:Downloads", "builtin"),
    AppEntry("Документы", "shell:Personal", "builtin"),
    AppEntry("Рабочий стол", "shell:Desktop", "builtin"),
    AppEntry("Изображения", "shell:My Pictures", "builtin"),
]
BUILTIN_WORDS = {
    "блокнот": "Блокнот", "калькулятор": "Калькулятор", "проводник": "Проводник", "мой компьютер": "Проводник",
    "этот компьютер": "Проводник", "диспетчер задач": "Диспетчер задач", "диспетчер": "Диспетчер задач",
    "параметры": "Параметры Windows", "настройки windows": "Параметры Windows", "настройки виндовс": "Параметры Windows",
    "настройки": "Параметры Windows", "налаштування": "Параметры Windows", "панель управления": "Панель управления",
    "командную строку": "Командная строка", "командная строка": "Командная строка", "консоль": "Командная строка",
    "пейнт": "Paint", "паинт": "Paint", "ножницы": "Ножницы", "корзину": "Корзина", "корзина": "Корзина",
    "загрузки": "Загрузки", "папку загрузки": "Загрузки", "завантаження": "Загрузки", "документы": "Документы",
    "рабочий стол": "Рабочий стол", "картинки": "Изображения", "изображения": "Изображения", "фото": "Изображения",
}

SITES = {
    "ютуб": "https://www.youtube.com", "youtube": "https://www.youtube.com", "ютюб": "https://www.youtube.com",
    "гугл": "https://www.google.com", "google": "https://www.google.com", "браузер": "https://www.google.com",
    "интернет": "https://www.google.com", "інтернет": "https://www.google.com",
    "твич": "https://www.twitch.tv", "twitch": "https://www.twitch.tv", "вк": "https://vk.com", "вконтакте": "https://vk.com",
    "гитхаб": "https://github.com", "github": "https://github.com", "почту": "https://mail.google.com",
    "почта": "https://mail.google.com", "гмейл": "https://mail.google.com", "переводчик": "https://translate.google.com",
    "перекладач": "https://translate.google.com", "карты": "https://www.google.com/maps", "мапи": "https://www.google.com/maps",
    "википедию": "https://ru.wikipedia.org", "википедия": "https://ru.wikipedia.org", "реддит": "https://www.reddit.com",
    "инстаграм": "https://www.instagram.com", "инсту": "https://www.instagram.com", "тикток": "https://www.tiktok.com",
    "нетфликс": "https://www.netflix.com", "аниме": "https://jut.su", "чат гпт": "https://chatgpt.com",
    "клод": "https://claude.ai", "claude": "https://claude.ai", "погоду": "https://www.google.com/search?q=погода",
    "погода": "https://www.google.com/search?q=погода", "олх": "https://www.olx.pl", "аллегро": "https://allegro.pl",
}

# Системные процессы, которые нельзя «закрыть» голосом.
PROTECTED = {"explorer", "svchost", "csrss", "winlogon", "dwm", "lsass", "services", "smss", "system", "wininit",
             "fontdrvhost", "registry", "jarvis", "audiodg", "searchhost", "sihost", "ctfmon", "runtimebroker",
             "taskhostw", "spoolsv", "memcompression", "securityhealthservice", "msmpeng"}

_SKIP = re.compile(r"(uninstall|удал|деинстал|readme|read me|help|справк|документац|website|веб-сайт|сайт|license|лиценз|"
                   r"release notes|changelog|manual|руководств|support|поддержк|feedback|repair|восстанов)", re.I)


class AppIndex:
    def __init__(self):
        self.entries: list[AppEntry] = list(BUILTINS)
        self._lock = threading.Lock()
        self.ready = False

    def refresh_async(self):
        threading.Thread(target=self.refresh, name="apps-index", daemon=True).start()

    def refresh(self):
        found: dict[str, AppEntry] = {}
        if IS_WINDOWS:
            for fn in (_start_apps, _shortcuts, _steam_games):
                try:
                    for e in fn():
                        k = e.name.lower()
                        if k not in found or (e.kind == "game" and found[k].kind != "game"):
                            found[k] = e
                except Exception as ex:  # noqa: BLE001
                    log.get().warning("apps index %s: %s", fn.__name__, ex)
        with self._lock:
            self.entries = list(BUILTINS) + list(found.values())
            self.ready = True
        log.get().info("apps index: %d entries", len(self.entries))

    def find(self, spoken: str):
        """Название голосом → (AppEntry, уверенность) или (None, 0)."""
        q = normalize(spoken)
        q = re.sub(r"^(приложение|программу|игру|гру|сайт)\s+", "", q)
        if not q:
            return None, 0.0
        if q in SITES:
            return AppEntry(q, SITES[q], "site"), 1.0
        if q in BUILTIN_WORDS:
            want = BUILTIN_WORDS[q]
            for e in BUILTINS:
                if e.name == want:
                    return e, 1.0
        target_name = ALIASES.get(q)
        with self._lock:
            entries = list(self.entries)
        if target_name:
            best, score = self._best(target_name, entries)
            if best and score >= 0.7:
                return best, 0.99
        best, score = self._best(q, entries)
        if target_name and (not best or score < 0.7):
            # Знаем, что это, но программа не нашлась — пусть ответ об этом скажет.
            return AppEntry(target_name, "", "missing"), 0.0
        return best, score

    @staticmethod
    def _best(q, entries):
        best, score = None, 0.0
        for e in entries:
            s = similarity(q, e.name)
            if e.kind == "game":
                s += 0.01
            if s > score:
                best, score = e, s
        return best, score


def _hidden():
    if not IS_WINDOWS:
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {"startupinfo": si, "creationflags": 0x08000000}  # CREATE_NO_WINDOW


def _start_apps():
    """Все приложения из меню «Пуск», включая магазинные (Spotify, WhatsApp, Minecraft Launcher)."""
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
           "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }"]
    out = subprocess.run(cmd, capture_output=True, timeout=30, **_hidden()).stdout.decode("utf-8", "replace")
    for line in out.splitlines():
        if "\t" not in line:
            continue
        name, appid = line.split("\t", 1)
        name, appid = name.strip(), appid.strip()
        if not name or not appid or _SKIP.search(name):
            continue
        proc = ""
        if "\\" in appid and appid.lower().endswith(".exe"):
            proc = os.path.splitext(os.path.basename(appid))[0]
        yield AppEntry(name, "shell:AppsFolder\\" + appid, "app", proc)


def _shortcuts():
    dirs = [os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
            os.path.join(os.environ.get("PUBLIC", ""), "Desktop")]
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for f in files:
                stem, ext = os.path.splitext(f)
                if ext.lower() in (".lnk", ".url", ".appref-ms") and not _SKIP.search(stem):
                    yield AppEntry(stem, os.path.join(root, f), "app")


def _steam_root():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return winreg.QueryValueEx(k, "SteamPath")[0]
    except Exception:  # noqa: BLE001
        p = r"C:\Program Files (x86)\Steam"
        return p if os.path.isdir(p) else None


def _steam_games():
    root = _steam_root()
    if not root:
        return
    libs = {os.path.normpath(root)}
    vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
    try:
        text = open(vdf, encoding="utf-8", errors="replace").read()
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.add(os.path.normpath(m.group(1).replace("\\\\", "\\")))
    except OSError:
        pass
    for lib in libs:
        apps = os.path.join(lib, "steamapps")
        if not os.path.isdir(apps):
            continue
        for f in os.listdir(apps):
            if not (f.startswith("appmanifest_") and f.endswith(".acf")):
                continue
            try:
                t = open(os.path.join(apps, f), encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            aid = re.search(r'"appid"\s+"(\d+)"', t)
            name = re.search(r'"name"\s+"([^"]+)"', t)
            inst = re.search(r'"installdir"\s+"([^"]+)"', t)
            if not aid or not name:
                continue
            n = name.group(1)
            if re.search(r"(redistributable|steamworks|proton|runtime|dedicated server|sdk\b)", n, re.I):
                continue
            folder = os.path.join(apps, "common", inst.group(1)) if inst else ""
            yield AppEntry(n, f"steam://rungameid/{aid.group(1)}", "game", "", folder)


def running_processes():
    import psutil
    out = {}
    for p in psutil.process_iter(["name", "pid"]):
        try:
            n = (p.info["name"] or "").lower()
            base = n[:-4] if n.endswith(".exe") else n
            if base and base not in PROTECTED:
                out.setdefault(base, []).append(p)
        except Exception:  # noqa: BLE001
            continue
    return out
