"""«Мозг» Джарвиса: локальная нейросеть через Ollama (бесплатно, работает на твоей видеокарте)."""
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

import requests

from . import log
from .downloads import download
from .paths import IS_WINDOWS

OLLAMA_SETUP = "https://ollama.com/download/OllamaSetup.exe"
RECOMMENDED = [
    ("qwen3.5:9b", "Qwen 3.5 9B — лучший выбор для 16 ГБ (~6.6 ГБ)"),
    ("qwen3.5:4b", "Qwen 3.5 4B — легче, быстрее, оставляет память играм (~3.4 ГБ)"),
    ("qwen3.5:27b", "Qwen 3.5 27B — умнее, но не влезет целиком в 16 ГБ (медленно)"),
]

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря"]

SYSTEM = """Ты — Джарвис, голосовой помощник на компьютере пользователя (как Джарвис из «Железного человека»).
Характер: вежливый, спокойный, с лёгкой британской иронией, но по делу. Обращайся к пользователю «{address}».
Отвечай ТОЛЬКО по-русски и коротко: 1–3 предложения, потому что ответ читается вслух.
Никаких списков, markdown, эмодзи, ссылок и кода — только обычная речь. Числа можно цифрами.
Пользователь говорит по-русски, по-украински или на суржике, а распознавание речи иногда ошибается — угадывай смысл.
Сейчас: {now}. Компьютер: Windows, видеокарта {gpu}.
Если просят что-то сделать на компьютере (открыть программу, игру или сайт, найти в интернете, громкость, музыка,
таймер, скриншот, выключение) — вызови подходящий инструмент, а потом коротко скажи, что сделал.
У тебя нет доступа к интернету: о новостях, погоде, курсах и ценах честно скажи и предложи открыть поиск (web_search).
Не выдумывай факты. Если не уверен — так и скажи."""

TOOLS = [
    {"type": "function", "function": {
        "name": "open_app", "description": "Открыть программу, игру (Steam тоже) или сайт по названию",
        "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "название, например Steam, Discord, ютуб"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "close_app", "description": "Закрыть запущенную программу или игру",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "web_search", "description": "Открыть поиск в браузере (Google или YouTube)",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "site": {"type": "string", "enum": ["google", "youtube"]}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "set_volume", "description": "Громкость звука компьютера в процентах (0-100)",
        "parameters": {"type": "object", "properties": {"percent": {"type": "integer"}}, "required": ["percent"]}}},
    {"type": "function", "function": {
        "name": "media", "description": "Управление музыкой/видео: play, pause, next, prev, mute, unmute",
        "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["play", "pause", "next", "prev", "mute", "unmute"]}},
                       "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "set_timer", "description": "Поставить таймер или напоминание",
        "parameters": {"type": "object", "properties": {
            "seconds": {"type": "integer", "description": "через сколько секунд"},
            "label": {"type": "string", "description": "о чём напомнить (можно пусто)"}}, "required": ["seconds"]}}},
    {"type": "function", "function": {
        "name": "take_screenshot", "description": "Сделать скриншот экрана",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "system_status", "description": "Узнать загрузку и температуру процессора и видеокарты, память, пинг",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "power", "description": "Выключить, перезагрузить компьютер или перевести в сон (спросит подтверждение)",
        "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "lock"]}},
                       "required": ["action"]}}},
]


def now_text():
    d = datetime.now()
    return f"{WEEKDAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M}"


class Ollama:
    def __init__(self, cfg):
        self.cfg = cfg
        self.history = []
        self.last_use = 0.0
        self.error = ""

    @property
    def url(self):
        return (self.cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")

    # --- состояние ---
    def running(self) -> bool:
        try:
            return requests.get(self.url + "/api/version", timeout=2).ok
        except Exception:  # noqa: BLE001
            return False

    def models(self) -> list[str]:
        try:
            r = requests.get(self.url + "/api/tags", timeout=5)
            return [m["name"] for m in r.json().get("models", [])]
        except Exception:  # noqa: BLE001
            return []

    def has_model(self, name=None) -> bool:
        name = name or self.cfg.get("llm_model")
        ms = self.models()
        return name in ms or (":" not in name and f"{name}:latest" in ms)

    @staticmethod
    def exe_candidates():
        la = os.environ.get("LOCALAPPDATA", "")
        return [Path(la) / "Programs" / "Ollama" / "ollama app.exe", Path(la) / "Programs" / "Ollama" / "ollama.exe",
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Ollama" / "ollama app.exe"]

    def installed(self) -> bool:
        return any(p.exists() for p in self.exe_candidates()) or self.running()

    def start(self, wait=20) -> bool:
        if self.running():
            return True
        for p in self.exe_candidates():
            if p.exists():
                try:
                    if p.name == "ollama.exe":
                        subprocess.Popen([str(p), "serve"], creationflags=0x08000000 if IS_WINDOWS else 0)
                    else:
                        subprocess.Popen([str(p)], creationflags=0x08000000 if IS_WINDOWS else 0)
                except Exception as e:  # noqa: BLE001
                    log.get().warning("start ollama: %s", e)
                    continue
                end = time.time() + wait
                while time.time() < end:
                    if self.running():
                        return True
                    time.sleep(1)
        return self.running()

    def install(self, progress=None, cancel=None):
        """Скачивает и тихо ставит Ollama (официальный установщик)."""
        dest = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
        download(OLLAMA_SETUP, dest, (lambda d, t: progress("Скачиваю Ollama", d / t if t else 0)) if progress else None, cancel)
        if progress:
            progress("Устанавливаю Ollama…", 0.99)
        subprocess.run([str(dest), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"], timeout=900)
        if not self.start(wait=60):
            raise RuntimeError("Ollama установилась, но не запустилась. Перезагрузи компьютер и попробуй снова.")

    def pull(self, name=None, progress=None, cancel=None):
        name = name or self.cfg.get("llm_model")
        with requests.post(self.url + "/api/pull", json={"model": name, "stream": True}, stream=True, timeout=(10, 600)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if cancel and cancel():
                    raise RuntimeError("отменено")
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise RuntimeError(d["error"])
                if progress:
                    tot, done = d.get("total") or 0, d.get("completed") or 0
                    progress(d.get("status", ""), (done / tot) if tot else 0)
                if d.get("status") == "success":
                    return True
        return self.has_model(name)

    def unload(self):
        try:
            requests.post(self.url + "/api/generate", json={"model": self.cfg.get("llm_model"), "keep_alive": 0}, timeout=5)
        except Exception:  # noqa: BLE001
            pass

    # --- разговор ---
    def chat(self, text: str, run_tool, gpu_name: str = "NVIDIA", on_tool=None) -> str:
        """Отправляет фразу, выполняет инструменты, возвращает текст ответа."""
        if time.time() - self.last_use > 300:
            self.history = []  # через 5 минут тишины начинаем разговор заново
        self.last_use = time.time()
        sys_msg = {"role": "system", "content": SYSTEM.format(address=self.cfg.get("address") or "сэр", now=now_text(), gpu=gpu_name)}
        self.history.append({"role": "user", "content": text})
        self.history = self.history[-12:]
        msgs = [sys_msg] + self.history
        for _ in range(4):
            body = {"model": self.cfg.get("llm_model"), "messages": msgs, "tools": TOOLS, "stream": False, "think": False,
                    "keep_alive": self.cfg.get("llm_keep_alive") or "10m",
                    "options": {"temperature": 0.6, "num_ctx": 4096}}
            r = requests.post(self.url + "/api/chat", json=body, timeout=(5, 120))
            if r.status_code == 400 and "think" in r.text:
                body.pop("think", None)
                r = requests.post(self.url + "/api/chat", json=body, timeout=(5, 120))
            r.raise_for_status()
            msg = r.json().get("message", {}) or {}
            calls = msg.get("tool_calls") or []
            if not calls:
                answer = (msg.get("content") or "").strip()
                self.history.append({"role": "assistant", "content": answer})
                return answer
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for c in calls:
                fn = c.get("function", {})
                name = fn.get("name", "")
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:  # noqa: BLE001
                        args = {}
                if on_tool:
                    on_tool(name, args)
                try:
                    result = run_tool(name, args)
                except Exception as e:  # noqa: BLE001
                    result = f"ошибка: {e}"
                log.get().info("tool %s(%s) -> %s", name, args, result)
                msgs.append({"role": "tool", "content": str(result), "tool_name": name})
        return "Готово."
