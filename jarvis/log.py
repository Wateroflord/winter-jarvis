"""Лог в %LOCALAPPDATA%\\Jarvis\\jarvis.log (его можно приложить, если что-то сломалось)."""
import logging
import sys
from logging.handlers import RotatingFileHandler

from .paths import data_dir

_done = False


def setup() -> logging.Logger:
    global _done
    log = logging.getLogger("jarvis")
    if _done:
        return log
    _done = True
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(threadName)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    try:
        fh = RotatingFileHandler(data_dir() / "jarvis.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except Exception:  # noqa: BLE001
        pass
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    return log


def get() -> logging.Logger:
    return logging.getLogger("jarvis")
