"""Файлы: найти файл, разобрать «Загрузки» по папкам (с подтверждением), что занимает место на диске."""
import json
import os
import shutil
import time
from pathlib import Path

from .apps_index import similarity
from .paths import sub

KINDS = {
    "Изображения": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".psd", ".aseprite", ".svg", ".ico"},
    "Видео": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv"},
    "Музыка": {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus"},
    "Документы": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".odt", ".rtf", ".csv", ".md"},
    "Архивы": {".zip", ".rar", ".7z", ".tar", ".gz", ".xz"},
    "Программы": {".exe", ".msi", ".msix", ".appx", ".apk", ".bat"},
    "Торренты": {".torrent"},
    "3D и игры": {".blend", ".fbx", ".obj", ".unitypackage", ".rbxl", ".rbxlx", ".rbxm"},
}
SKIP_DIRS = {"appdata", "node_modules", ".git", "library", "$recycle.bin", "windows", "program files",
             "program files (x86)", "programdata", "steamapps", "temp"}


def home_dirs():
    h = Path.home()
    return [d for d in (h / "Desktop", h / "Documents", h / "Downloads", h / "Pictures", h / "Videos", h / "Music",
                        h / "OneDrive") if d.exists()]


def find_files(query: str, roots=None, limit: int = 8, budget_s: float = 6.0) -> list:
    """Файлы и папки, похожие по имени (Рабочий стол, Документы, Загрузки…). Самые похожие и свежие — первыми."""
    q = query.strip()
    if not q:
        return []
    found, t0 = [], time.time()
    for root in roots or home_dirs():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for name in filenames + dirnames:
                stem = os.path.splitext(name)[0]
                s = max(similarity(q, stem), 0.9 if q.lower() in name.lower() else 0)
                if s >= 0.6:
                    p = os.path.join(dirpath, name)
                    try:
                        mt = os.path.getmtime(p)
                    except OSError:
                        mt = 0
                    found.append((s, mt, p))
            if time.time() - t0 > budget_s:
                break
    found.sort(key=lambda x: (-round(x[0], 1), -x[1]))
    return [p for _, _, p in found[:limit]]


def kind_of(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return "Другое"


def plan_sort(folder: Path) -> dict:
    """Какие файлы из папки в какие подпапки переложить (только файлы в корне папки; ничего не удаляем)."""
    plan = {}
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return plan
    for e in entries:
        if not e.is_file() or e.name.startswith(".") or e.name.lower().endswith((".crdownload", ".part", ".tmp")):
            continue
        if e.name.lower() == "desktop.ini":
            continue
        plan.setdefault(kind_of(e.name), []).append(e.name)
    return plan


def describe_plan(plan: dict) -> str:
    if not plan:
        return "в папке нечего разбирать"
    total = sum(len(v) for v in plan.values())
    return f"{total} файлов: " + ", ".join(f"{k} — {len(v)}" for k, v in sorted(plan.items(), key=lambda kv: -len(kv[1])))


def apply_sort(folder: Path, plan: dict) -> str:
    """Перекладывает файлы по подпапкам. Журнал сохраняется, чтобы можно было вернуть («верни как было»)."""
    moved = []
    for kind, names in plan.items():
        dest = folder / kind
        dest.mkdir(exist_ok=True)
        for n in names:
            src = folder / n
            if not src.exists():
                continue
            target = dest / n
            i = 1
            while target.exists():
                target = dest / f"{Path(n).stem} ({i}){Path(n).suffix}"
                i += 1
            try:
                shutil.move(str(src), str(target))
                moved.append([str(src), str(target)])
            except OSError:
                continue
    (sub("logs") / "sort_undo.json").write_text(json.dumps(moved, ensure_ascii=False), encoding="utf-8")
    return f"разложил {len(moved)} файлов по папкам"


def undo_sort() -> str:
    f = sub("logs") / "sort_undo.json"
    try:
        moved = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "нечего возвращать"
    back = 0
    for src, target in reversed(moved):
        if os.path.exists(target) and not os.path.exists(src):
            try:
                shutil.move(target, src)
                back += 1
            except OSError:
                continue
    f.unlink(missing_ok=True)
    return f"вернул {back} файлов на место"


def _size(path: str, deadline: float) -> int:
    total = 0
    stack = [path]
    while stack and time.time() < deadline:
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir():
                            stack.append(e.path)
                        else:
                            total += e.stat().st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def fixed_drives() -> list:
    """Локальные диски (C:\\, E:\\ …), без флешек, сетевых и CD."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        out = []
        for i in range(26):
            if mask >> i & 1:
                d = f"{chr(65 + i)}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(d) == 3:  # DRIVE_FIXED
                    out.append(d)
        return out
    except Exception:  # noqa: BLE001
        return []


def disk_usage(path: str = "", budget_s: float = 12.0) -> str:
    """Свободное место и самые большие папки внутри path (по умолчанию — папка пользователя)."""
    base = path or str(Path.home())
    drive = os.path.splitdrive(base)[0] + os.sep if os.name == "nt" else "/"
    parts = []
    for d in ([drive] if path else fixed_drives() or [drive]):
        try:
            du = shutil.disk_usage(d)
            parts.append(f"Диск {d}: свободно {du.free / 2**30:.0f} ГБ из {du.total / 2**30:.0f} ГБ.")
        except OSError:
            continue
    head = " ".join(parts) or f"Диск {drive}: не смог прочитать."
    try:
        dirs = [e.path for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return head
    deadline = time.time() + budget_s
    per = max(0.5, budget_s / max(1, len(dirs)))
    sizes = []
    for d in dirs:
        sizes.append((_size(d, min(deadline, time.time() + per)), d))
    sizes.sort(reverse=True)
    top = "; ".join(f"{os.path.basename(d)} — {s / 2**30:.1f} ГБ" for s, d in sizes[:8] if s > 50 * 2**20)
    return head + (f" Больше всего в {base}: {top}" if top else "")
