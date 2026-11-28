"""Память Джарвиса о тебе: «Джарвис, запомни, что…». Хранится только у тебя на ПК (memory.json)."""
import threading
import time

from .config import JsonStore
from .text import normalize

MAX_FACTS = 60


class Memory:
    def __init__(self, store: JsonStore | None = None):
        self.store = store or JsonStore("memory.json")
        self._lock = threading.Lock()
        d = self.store.load()
        self.facts = [f for f in d.get("facts", []) if isinstance(f, dict) and f.get("text")]

    def _save(self):
        self.store.save({"facts": self.facts})

    def add(self, text: str) -> str:
        text = (text or "").strip().rstrip(".")
        if not text:
            return "нечего запоминать"
        text = text[0].upper() + text[1:]
        with self._lock:
            n = normalize(text)
            if any(normalize(f["text"]) == n for f in self.facts):
                return "уже помню"
            self.facts.append({"text": text, "t": int(time.time())})
            self.facts = self.facts[-MAX_FACTS:]
            self._save()
        return f"запомнил: {text}"

    def forget(self, what: str) -> str:
        """Удаляет факты, где встречаются слова из запроса. «всё» — очистить память."""
        w = normalize(what)
        with self._lock:
            if w in ("все", "всё", "всю память", "все что знаешь", "усе", "все про меня"):
                n = len(self.facts)
                self.facts = []
                self._save()
                return f"забыл всё ({n})"
            words = [x for x in w.split() if len(x) >= 3]
            if not words:
                return "не понял, что забыть"
            keep, gone = [], []
            for f in self.facts:
                fn = normalize(f["text"])
                hit = sum(1 for x in words if x[:5] in fn)
                (gone if hit >= max(1, len(words) // 2) else keep).append(f)
            self.facts = keep
            self._save()
        return ("забыл: " + "; ".join(f["text"] for f in gone)) if gone else "такого не помню"

    def remove_index(self, i: int):
        with self._lock:
            if 0 <= i < len(self.facts):
                self.facts.pop(i)
                self._save()

    def prompt_block(self) -> str:
        with self._lock:
            if not self.facts:
                return ""
            return "Что ты знаешь о пользователе (он сам просил запомнить):\n" + "\n".join(f"- {f['text']}" for f in self.facts)

    def describe(self) -> str:
        with self._lock:
            if not self.facts:
                return "Пока я ничего о вас не запоминал. Скажите: «Джарвис, запомни, что…»."
            items = [f["text"] for f in self.facts[-8:]]
        return "Я помню: " + "; ".join(items) + "."
