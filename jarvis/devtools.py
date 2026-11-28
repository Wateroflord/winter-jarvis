"""Помощник для Unity и Roblox Studio: открыть проект/место, объяснить ошибки из логов, собрать билд Unity."""
import glob
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import requests

from . import log
from .apps_index import similarity
from .paths import IS_WINDOWS, sub

NO_WINDOW = 0x08000000

ERROR_RX = re.compile(r"(error CS\d+|Exception|NullReference|Assertion failed|Compilation failed|"
                      r"\bError\b|\berror\b:|Script error|Stack Begin|attempt to (index|call|perform)|Infinite yield)", re.I)


def _appdata():
    return Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming")))


def _localappdata():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))


def _best(items, name, key):
    """Лучшее совпадение по названию (с учётом транслита) или None."""
    name = (name or "").strip()
    if not items:
        return None
    if not name:
        return items[0]
    scored = sorted(((similarity(name, key(x)), i, x) for i, x in enumerate(items)), key=lambda t: (-t[0], t[1]))
    return scored[0][2] if scored[0][0] >= 0.55 else None


# --- Unity ---------------------------------------------------------------------------------------
def parse_hub_projects(data) -> list:
    """projects-v1.json Unity Hub → [{name, path, version, ts}], свежие сверху."""
    d = data.get("data", data) if isinstance(data, dict) else {}
    out = []
    for key, p in (d.items() if isinstance(d, dict) else []):
        if not isinstance(p, dict):
            continue
        path = p.get("path") or key
        out.append({"name": p.get("title") or Path(path).name, "path": path, "version": p.get("version") or "",
                    "ts": float(p.get("lastModified") or 0)})
    out.sort(key=lambda x: -x["ts"])
    return out


_scan_cache = {"t": 0.0, "items": []}


def _scan_roots():
    home = Path.home()
    roots = [home / "Documents", home / "Desktop", home / "Downloads", home / "OneDrive" / "Documents",
             home / "Unity Projects", home / "UnityProjects", home / "Projects"]
    if IS_WINDOWS:
        for letter in "CDEFGH":
            d = Path(f"{letter}:/")
            if d.exists():
                roots.append(d)
    return roots


def scan_unity_projects(roots=None, depth: int = 3) -> list:
    """Проекты Unity на дисках: папки, где есть ProjectSettings/ProjectVersion.txt (если Unity Hub их не помнит)."""
    skip = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "appdata", "library",
            "node_modules", ".git", "steamapps", "system volume information", "temp", "packages"}
    out, seen = [], set()

    def walk(d: Path, left: int):
        try:
            if (d / "ProjectSettings" / "ProjectVersion.txt").exists() and (d / "Assets").is_dir():
                key = os.path.normcase(str(d))
                if key not in seen:
                    seen.add(key)
                    ver = ""
                    try:
                        m = re.search(r"m_EditorVersion:\s*(\S+)", (d / "ProjectSettings" / "ProjectVersion.txt").read_text(
                            encoding="utf-8", errors="replace"))
                        ver = m.group(1) if m else ""
                    except OSError:
                        pass
                    out.append({"name": d.name, "path": str(d), "version": ver, "ts": d.stat().st_mtime})
                return
            if left <= 0:
                return
            for c in d.iterdir():
                if c.is_dir() and c.name.lower() not in skip and not c.name.startswith("."):
                    walk(c, left - 1)
        except OSError:
            return

    for r in roots if roots is not None else _scan_roots():
        walk(Path(r), depth)
    return sorted(out, key=lambda x: -x["ts"])


def unity_projects() -> list:
    f = _appdata() / "UnityHub" / "projects-v1.json"
    try:
        hub = parse_hub_projects(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        hub = []
    if time.time() - _scan_cache["t"] > 600:
        _scan_cache.update(t=time.time(), items=scan_unity_projects())
    known = {os.path.normcase(p["path"]) for p in hub}
    return hub + [p for p in _scan_cache["items"] if os.path.normcase(p["path"]) not in known]


def unity_editor(version: str):
    """Путь к Unity.exe нужной версии (или любой установленной, если такой нет)."""
    cands = []
    try:
        for e in json.loads((_appdata() / "UnityHub" / "editors-v2.json").read_text(encoding="utf-8")).get("data", []):
            loc = e.get("location")
            loc = loc[0] if isinstance(loc, list) and loc else loc
            if loc:
                cands.append((e.get("version", ""), Path(loc)))
    except (OSError, ValueError, AttributeError):
        pass
    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Unity" / "Hub" / "Editor"]
    try:
        sec = json.loads((_appdata() / "UnityHub" / "secondaryInstallPath.json").read_text(encoding="utf-8"))
        if isinstance(sec, str) and sec:
            roots.append(Path(sec))
    except (OSError, ValueError):
        pass
    for r in roots:
        for exe in glob.glob(str(r / "*" / "Editor" / "Unity.exe")):
            cands.append((Path(exe).parent.parent.name, Path(exe)))
    cands = [(v, p) for v, p in cands if p.exists()]
    for v, p in cands:
        if v == version:
            return p
    return sorted(cands, key=lambda c: c[0], reverse=True)[0][1] if cands else None


def unity_list_text() -> str:
    ps = unity_projects()
    return ", ".join(p["name"] for p in ps[:12]) if ps else "в Unity Hub нет проектов"


def open_unity_project(name: str) -> str:
    p = _best(unity_projects(), name, lambda x: x["name"])
    if not p:
        return f"не нашёл такой проект Unity. Есть: {unity_list_text()}"
    exe = unity_editor(p["version"])
    if not exe:
        return "не нашёл установленный Unity (Unity Hub → Installs)"
    subprocess.Popen([str(exe), "-projectPath", p["path"]], creationflags=NO_WINDOW if IS_WINDOWS else 0)
    return f"открываю проект {p['name']} в Unity {p['version']}".strip()


def unity_is_open(path: str) -> bool:
    """Проект открыт в редакторе (Unity держит Temp/UnityLockfile)."""
    lock = Path(path) / "Temp" / "UnityLockfile"
    if not lock.exists():
        return False
    try:
        os.remove(lock)  # если удалилось — редактор не держит файл, это остаток после вылета
        return False
    except OSError:
        return True


def extract_errors(text: str, limit: int = 12) -> list:
    """Последние уникальные строки с ошибками из лога."""
    seen, out = set(), []
    for line in reversed(text.splitlines()):
        s = line.strip()
        if not s or not ERROR_RX.search(s) or "warning" in s.lower()[:40]:
            continue
        key = re.sub(r"\d+", "#", s)[:160]
        if key in seen:
            continue
        seen.add(key)
        out.append(s[:400])
        if len(out) >= limit:
            break
    return list(reversed(out))


def _tail(path: Path, size: int = 400_000) -> str:
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - size))
        return f.read().decode("utf-8", "replace")


def unity_errors() -> str:
    log_path = _localappdata() / "Unity" / "Editor" / "Editor.log"
    if not log_path.exists():
        return "лог Unity не найден — Unity ещё не запускали"
    errs = extract_errors(_tail(log_path))
    if not errs:
        return "в логе Unity ошибок нет"
    return "Ошибки из лога Unity (последние):\n" + "\n".join(errs)


class UnityBuild:
    """Сборка в фоне: Unity -batchmode -buildWindows64Player. on_done(успех, текст) — по окончании."""
    running = None

    @classmethod
    def start(cls, name: str, on_done) -> str:
        if cls.running:
            return f"уже собираю {cls.running}"
        p = _best(unity_projects(), name, lambda x: x["name"])
        if not p:
            return f"не нашёл проект для билда. Есть: {unity_list_text()}"
        if unity_is_open(p["path"]):
            return f"проект {p['name']} открыт в Unity — закрой редактор, тогда соберу (или собери через File → Build)"
        exe = unity_editor(p["version"])
        if not exe:
            return "не нашёл установленный Unity"
        out_dir = Path(p["path"]) / "Builds" / "Windows"
        safe = re.sub(r"[^\w\-]+", "_", p["name"]) or "Game"
        log_file = sub("logs") / f"unity_build_{safe}.log"
        args = [str(exe), "-batchmode", "-quit", "-nographics", "-projectPath", p["path"],
                "-buildWindows64Player", str(out_dir / f"{safe}.exe"), "-logFile", str(log_file)]
        cls.running = p["name"]

        def work():
            t0 = time.time()
            try:
                code = subprocess.run(args, creationflags=NO_WINDOW if IS_WINDOWS else 0, timeout=3 * 3600).returncode
                text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
                ok = code == 0 and "Build Finished, Result: Failure" not in text and "error CS" not in text
                mins = (time.time() - t0) / 60
                if ok:
                    on_done(True, f"Билд {p['name']} готов за {mins:.0f} мин: папка Builds/Windows в проекте.", str(out_dir))
                else:
                    errs = extract_errors(text, 5)
                    on_done(False, f"Билд {p['name']} не собрался. " + ("Ошибка: " + errs[-1] if errs else
                                                                     f"Подробности в журнале {log_file.name}."), "")
            except Exception as e:  # noqa: BLE001
                on_done(False, f"Билд {p['name']} не получился: {e}", "")
            finally:
                cls.running = None
                log.get().info("unity build %s: %.0f с", p["name"], time.time() - t0)

        threading.Thread(target=work, name="unity-build", daemon=True).start()
        return f"начал собирать {p['name']} для Windows, это займёт несколько минут — скажу, когда закончу"


# --- Roblox Studio -------------------------------------------------------------------------------
def studio_exe():
    hits = glob.glob(str(_localappdata() / "Roblox" / "Versions" / "*" / "RobloxStudioBeta.exe"))
    hits += glob.glob(str(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Roblox" / "Versions" / "*" /
                          "RobloxStudioBeta.exe"))
    return max(hits, key=os.path.getmtime) if hits else None


def local_places() -> list:
    """Файлы мест .rbxl/.rbxlx в Документах, на Рабочем столе и в Загрузках (свежие сверху)."""
    home = Path.home()
    out = []
    for base in (home / "Documents", home / "Desktop", home / "Downloads", home / "OneDrive" / "Documents"):
        for pat in ("*.rbxl", "*.rbxlx", "*/*.rbxl", "*/*.rbxlx", "*/*/*.rbxl", "*/*/*.rbxlx"):
            out += glob.glob(str(base / pat))
    uniq = {os.path.normcase(p): p for p in out}
    return sorted(uniq.values(), key=os.path.getmtime, reverse=True)


def parse_places(text: str) -> list:
    """Строки «Название = ссылка или ID места» из настроек → [{name, place_id}]."""
    out = []
    for line in (text or "").splitlines():
        if "=" not in line:
            continue
        name, val = line.split("=", 1)
        m = re.search(r"(?:games/|placeId[=:])?(\d{5,})", val)
        if name.strip() and m:
            out.append({"name": name.strip(), "place_id": m.group(1)})
    return out


def universe_of(place_id: str) -> str:
    r = requests.get(f"https://apis.roblox.com/universes/v1/places/{place_id}/universe", timeout=10)
    r.raise_for_status()
    return str(r.json().get("universeId") or "")


def open_roblox_place(name: str, places_text: str = "") -> str:
    exe = studio_exe()
    if not exe:
        return "Roblox Studio не установлен"
    cloud = parse_places(places_text)
    files = [{"name": Path(p).stem, "path": p} for p in local_places()]
    items = [dict(x, kind="cloud") for x in cloud] + [dict(x, kind="file") for x in files]
    if not name.strip() or not items:
        subprocess.Popen([exe])
        return "открываю Roblox Studio" + ("" if items else " (мест не нашёл — можно добавить их в настройках, вкладка «Мозг»)")
    it = _best(items, name, lambda x: x["name"])
    if not it:
        names = ", ".join(x["name"] for x in items[:10])
        return f"не нашёл место «{name}». Есть: {names}"
    if it["kind"] == "file":
        subprocess.Popen([exe, it["path"]])
        return f"открываю {it['name']} в Roblox Studio"
    uid = universe_of(it["place_id"])
    os.startfile(f"roblox-studio:1+launchmode:edit+task:EditPlace+placeId:{it['place_id']}+universeId:{uid}")  # noqa: S606
    return f"открываю {it['name']} в Roblox Studio"


def roblox_errors() -> str:
    logs = glob.glob(str(_localappdata() / "Roblox" / "logs" / "*Studio*.log"))
    if not logs:
        return "логов Roblox Studio не нашёл — Studio ещё не запускали"
    newest = max(logs, key=os.path.getmtime)
    lines = []
    for line in _tail(Path(newest)).splitlines():
        if "FLog::Output" in line or "FLog::Error" in line or "Error" in line:
            lines.append(re.sub(r"^\S+,\S+,\S+,\S+\s*", "", line))
    errs = extract_errors("\n".join(lines))
    if not errs:
        return "в логе Roblox Studio ошибок нет (последний запуск)"
    return "Ошибки из Output Roblox Studio (последние):\n" + "\n".join(errs)
