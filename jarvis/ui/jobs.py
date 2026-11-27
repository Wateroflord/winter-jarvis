"""Фоновые задачи установки (Ollama, модель, пакет для видеокарты, модели распознавания) с прогрессом."""
import threading

from PySide6.QtCore import QObject, Signal

from .. import log


class Job(QObject):
    progress = Signal(str, float)   # текст, доля 0..1 (-1 — неизвестно)
    finished = Signal(bool, str)    # успех, сообщение

    def __init__(self, name, fn):
        super().__init__()
        self.name = name
        self.fn = fn
        self.running = False
        self.cancelled = False

    def start(self):
        if self.running:
            return
        self.running = True
        self.cancelled = False
        threading.Thread(target=self._run, name=f"job-{self.name}", daemon=True).start()

    def cancel(self):
        self.cancelled = True

    def _run(self):
        try:
            msg = self.fn(lambda text, frac=-1: self.progress.emit(text, float(frac)), lambda: self.cancelled)
            self.finished.emit(True, msg or "Готово")
        except Exception as e:  # noqa: BLE001
            log.get().warning("job %s: %s", self.name, e)
            self.finished.emit(False, str(e) or e.__class__.__name__)
        finally:
            self.running = False


class Jobs(QObject):
    """Общий список задач, чтобы окно настроек и приветствие видели одни и те же."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.jobs = {}

    def get(self, name, fn):
        if name not in self.jobs:
            self.jobs[name] = Job(name, fn)
        return self.jobs[name]
