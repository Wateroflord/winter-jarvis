"""Где лежат данные Джарвиса: настройки, модели, логи, скриншоты."""
import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


def data_dir() -> Path:
    base = os.environ.get("JARVIS_HOME")
    if base:
        p = Path(base)
    elif IS_WINDOWS:
        p = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Jarvis"
    else:
        p = Path.home() / ".local" / "share" / "jarvis"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    return sub("models")


def gpu_dir() -> Path:
    return sub("gpu")


def screenshots_dir() -> Path:
    if IS_WINDOWS:
        pics = Path(os.environ.get("USERPROFILE") or Path.home()) / "Pictures"
        if pics.is_dir():
            p = pics / "Jarvis"
            p.mkdir(parents=True, exist_ok=True)
            return p
    return sub("screenshots")


def resource(rel: str) -> Path:
    """Файл из сборки (assets/...) — и в exe (PyInstaller), и при запуске из исходников."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent.parent
    return root / rel


def exe_path() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    return f'{sys.executable} "{Path(__file__).resolve().parent.parent / "main.py"}"'
