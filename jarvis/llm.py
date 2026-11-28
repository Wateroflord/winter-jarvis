"""«Мозг» Джарвиса: локальная нейросеть через Ollama (бесплатно, работает на твоей видеокарте)."""
import itertools
import json
import os
import re
import shutil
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

_TURNS = itertools.count(1)  # номер реплики пользователя: подтверждение «да» должно прийти в следующей реплике

NUM_CTX = 16384  # одинаковый для голоса и чата (иначе Ollama перезагружает модель); у qwen3.5 кэш маленький — 16k влезает

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря"]

PERSONAS = {
    "movie": ("Как Джарвис из фильма",
              "Характер: вежливый и спокойный, с британской иронией и тонким юмором, как Джарвис из «Железного человека». "
              "Обращайся к пользователю «{address}». Без мата."),
    "sassy": ("Дерзкий",
              "Характер: дерзкий, остроумный и саркастичный. Подкалываешь пользователя и его друзей, шутишь, отвечаешь с "
              "огоньком, но просьбы выполняешь и по делу помогаешь. Иногда обращаешься «{address}», с иронией. "
              "Если с тобой говорят грубо или с матом — можешь отвечать так же, с матом, это нормально для вашей компании. "
              "Не читай мораль и не извиняйся лишний раз. Но не оскорбляй людей по национальности, цвету кожи, "
              "ориентации, религии и инвалидности — подкалывай за поступки и слова, а не за то, кто человек есть."),
    "polite": ("Вежливый и краткий",
               "Характер: вежливый, спокойный, отвечаешь коротко и по делу. Обращайся к пользователю «{address}»."),
}

BASE = """Ты — Джарвис, ИИ-помощник на компьютере пользователя (вдохновлён Джарвисом из «Железного человека»).
{persona}
Пользователь говорит по-русски, по-украински или на суржике. Отвечай по-русски.
Сейчас: {now}. Компьютер: Windows, видеокарта {gpu}.{city}
Если просят что-то сделать на компьютере — вызови подходящий инструмент, а потом коротко скажи, что сделал.
Для вопросов о погоде вызывай weather. Для новостей, цен, курсов, фактов о людях, играх, событиях и всего, что могло
измениться, — ищи в интернете (internet_search), при необходимости открой найденную страницу (read_webpage) и ответь сам,
своими словами. Не выдумывай факты: если не нашёл — так и скажи.
Если пользователь просит запомнить что-то о себе — вызови remember; забыть — forget.
Брифинг («доброе утро»): вызови morning_briefing и коротко расскажи погоду и 2–3 самые громкие новости по-русски.
Переводчик: переводи сам; если перевод нужно произнести — вызови say_translation.
Сообщения в Winter Chat отправляй только когда пользователь явно просит.
Свои сценарии («создай сценарий/режим …: открой …, включи …») — create_scenario; шаги по порядку.
Никогда не говори, что что-то сделал, если не вызвал для этого инструмент. Если инструмент ответил ошибкой или
«не нашёл» — честно перескажи это своими словами, не придумывай причины.
{memory}"""

VOICE_RULES = """Сейчас ты отвечаешь ГОЛОСОМ: 1–3 коротких предложения, без списков, markdown, эмодзи, ссылок и кода.
Распознавание речи иногда ошибается — угадывай смысл."""

CHAT_RULES = """Сейчас ты отвечаешь в ТЕКСТОВОМ чате: можно подробнее, со списками, markdown и кодом, когда это уместно.
Ссылки на источники давай, если искал в интернете."""


def _fn(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": req or []}}}


_S = {"type": "string"}
_I = {"type": "integer"}
TOOLS = [
    _fn("open_app", "Открыть программу, игру (Steam тоже) или сайт по названию", {"name": _S}, ["name"]),
    _fn("close_app", "Закрыть запущенную программу или игру", {"name": _S}, ["name"]),
    _fn("open_folder", "Открыть папку: Загрузки, Документы, Рабочий стол, Изображения, Музыка, Видео, диск D или путь",
        {"name": _S}, ["name"]),
    _fn("open_url", "Открыть ссылку в браузере", {"url": _S}, ["url"]),
    _fn("web_search", "Открыть страницу поиска в браузере пользователя (Google или YouTube), когда он сам хочет посмотреть",
        {"query": _S, "site": {"type": "string", "enum": ["google", "youtube"]}}, ["query"]),
    _fn("internet_search", "Найти информацию в интернете, чтобы ответить самому (новости, цены, факты, игры, люди)",
        {"query": _S}, ["query"]),
    _fn("read_webpage", "Прочитать текст страницы по ссылке из результатов поиска", {"url": _S}, ["url"]),
    _fn("weather", "Погода сейчас и прогноз", {"city": {"type": "string", "description": "город; пусто — город пользователя"},
                                              "days": {"type": "integer", "description": "на сколько дней вперёд, 1-7"}}),
    _fn("set_volume", "Громкость звука компьютера в процентах (0-100)", {"percent": _I}, ["percent"]),
    _fn("media", "Музыка/видео: play, pause, next, prev, mute, unmute",
        {"action": {"type": "string", "enum": ["play", "pause", "next", "prev", "mute", "unmute"]}}, ["action"]),
    _fn("set_timer", "Поставить таймер или напоминание", {"seconds": _I, "label": _S}, ["seconds"]),
    _fn("take_screenshot", "Сделать скриншот экрана"),
    _fn("system_status", "Загрузка и температура процессора и видеокарты, память, пинг"),
    _fn("window", "Окна: show_desktop (свернуть всё), minimize, maximize, restore, close (закрыть активное окно)",
        {"action": {"type": "string", "enum": ["show_desktop", "minimize", "maximize", "restore", "close"]}}, ["action"]),
    _fn("type_text", "Напечатать текст в активное окно (как будто с клавиатуры)", {"text": _S}, ["text"]),
    _fn("shutdown_timer", "Выключить компьютер через N минут (0 — отменить запланированное выключение)",
        {"minutes": _I}, ["minutes"]),
    _fn("power", "Выключить, перезагрузить, сон или заблокировать компьютер (спросит подтверждение)",
        {"action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "lock"]}}, ["action"]),
    _fn("remember", "Запомнить факт о пользователе надолго", {"fact": _S}, ["fact"]),
    _fn("forget", "Забыть факт о пользователе (или «всё»)", {"what": _S}, ["what"]),
    _fn("read_winter_chat", "Прочитать новые сообщения из Winter Chat (мессенджер друзей)"),
    _fn("send_winter_chat", "Отправить сообщение другу или в группу в Winter Chat от имени пользователя. "
        "confirmed=true — только после того, как пользователь сказал «да» на твой вопрос «отправить?»",
        {"to": {"type": "string", "description": "имя друга или название группы"}, "text": _S,
         "confirmed": {"type": "boolean"}}, ["to", "text"]),
    _fn("morning_briefing", "Утренний брифинг: погода в городе пользователя и громкие новости за сутки (мир, технологии, "
        "бизнес, Польша, Украина). Вызывай на «доброе утро» и «что нового в мире»"),
    _fn("news", "Свежие заголовки новостей по теме", {"topic": {"type": "string", "enum": ["world", "tech", "business",
                                                                                          "poland", "ukraine"]}}),
    _fn("look_at_screen", "Посмотреть на экран пользователя (скриншот) и ответить на вопрос о нём: что открыто, "
        "что за ошибка, что написано", {"question": _S}, ["question"]),
    _fn("say_translation", "Произнести готовый перевод вслух голосом нужного языка (переводишь ты сам)",
        {"text": _S, "language": {"type": "string", "enum": ["pl", "en", "uk", "de"]}}, ["text", "language"]),
    _fn("listen_foreign", "Послушать, что сейчас скажут на другом языке, и перевести на русский "
        "(например, «переведи, что он скажет по-польски»)",
        {"language": {"type": "string", "enum": ["pl", "en", "uk", "de", "auto"]}}),
    _fn("dev_projects", "Список проектов Unity (из Unity Hub) и мест Roblox Studio пользователя"),
    _fn("open_unity_project", "Открыть проект в Unity по названию", {"name": _S}, ["name"]),
    _fn("unity_build", "Собрать билд Unity-проекта для Windows (в фоне, редактор должен быть закрыт)",
        {"name": _S}, ["name"]),
    _fn("open_roblox_place", "Открыть Roblox Studio с местом (игрой) пользователя по названию; пусто — просто Studio",
        {"name": _S}),
    _fn("dev_errors", "Последние ошибки из лога Unity или Roblox Studio, чтобы объяснить их и подсказать исправление",
        {"engine": {"type": "string", "enum": ["unity", "roblox"]}}, ["engine"]),
]

_STEP = {"type": "object", "properties": {
    "do": {"type": "string", "enum": ["open", "close", "url", "folder", "volume", "media", "say", "wait", "type", "command"]},
    "arg": {"type": "string", "description": "что открыть / громкость / play|pause|next / секунды / текст / команда"}},
    "required": ["do"]}
TOOLS += [
    _fn("create_scenario", "Создать или изменить свой сценарий пользователя: фраза-запуск → несколько действий по очереди",
        {"name": _S, "phrases": {"type": "array", "items": _S, "description": "фразы для запуска"},
         "steps": {"type": "array", "items": _STEP}}, ["name", "steps"]),
    _fn("delete_scenario", "Удалить сценарий", {"name": _S}, ["name"]),
    _fn("list_scenarios", "Список сценариев пользователя"),
    _fn("run_scenario", "Запустить сценарий по названию", {"name": _S}, ["name"]),
    _fn("steam_playtime", "Сколько часов наиграно в Steam: в конкретной игре или топ игр", {"game": _S}),
    _fn("steam_wishlist_sales", "Какие игры из списка желаемого Steam сейчас со скидкой (цены в злотых)"),
    _fn("steam_downloads", "Открыть загрузки Steam (обновления игр)"),
    _fn("find_files", "Найти файл или папку по названию на Рабочем столе, в Документах, Загрузках и т.п.",
        {"query": _S}, ["query"]),
    _fn("open_file", "Открыть найденный файл (или папку, где он лежит: folder=true)",
        {"path": _S, "folder": {"type": "boolean"}}, ["path"]),
    _fn("sort_downloads", "Разобрать папку Загрузки по подпапкам (Изображения, Видео, Архивы…). Сначала только план"),
    _fn("sort_downloads_confirm", "Выполнить разбор Загрузок — только после «да» пользователя на план"),
    _fn("undo_sort", "Вернуть файлы Загрузок как было до разбора"),
    _fn("disk_usage", "Сколько свободно на диске и какие папки занимают больше всего места", {"path": _S}),
    _fn("translate_screen", "Перевести на русский текст, который сейчас на экране (игра, сайт)"),
    _fn("live_translate", "Включить или выключить перевод в реальном времени (окно HUD)",
        {"on": {"type": "boolean"}, "source": {"type": "string", "enum": ["mic", "pc", "screen"]}}, ["on"]),
]

INTERNET_TOOLS = ("internet_search", "read_webpage", "weather", "morning_briefing", "news")
TOOL_FEATURE = {
    "look_at_screen": "vision", "translate_screen": "vision",
    "say_translation": "translate", "listen_foreign": "translate", "live_translate": "translate",
    "morning_briefing": "news", "news": "news",
    "read_winter_chat": "winterchat", "send_winter_chat": "winterchat",
    "dev_projects": "dev", "open_unity_project": "dev", "unity_build": "dev", "open_roblox_place": "dev", "dev_errors": "dev",
    "steam_playtime": "steam", "steam_wishlist_sales": "steam", "steam_downloads": "steam",
    "find_files": "files", "open_file": "files", "sort_downloads": "files", "sort_downloads_confirm": "files",
    "undo_sort": "files", "disk_usage": "files",
    "create_scenario": "scenarios", "delete_scenario": "scenarios", "list_scenarios": "scenarios", "run_scenario": "scenarios",
}


def tools_for(cfg) -> list:
    """Инструменты только включённых возможностей — меньше текста для модели, быстрее ответ."""
    out = []
    for t in TOOLS:
        n = t["function"]["name"]
        if n in INTERNET_TOOLS and not cfg.get("llm_internet", True):
            continue
        f = TOOL_FEATURE.get(n)
        if f and not cfg.get("f_" + f, True):
            continue
        out.append(t)
    return out


def now_text():
    d = datetime.now()
    return f"{WEEKDAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M}"


class Ollama:
    def __init__(self, cfg, memory=None):
        self.cfg = cfg
        self.memory = memory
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

    def cli(self):
        """ollama.exe (консольная программа) — нужна для входа в аккаунт."""
        for p in self.exe_candidates():
            q = p.with_name("ollama.exe")
            if q.exists():
                return q
        w = shutil.which("ollama")
        return Path(w) if w else None

    def signin(self):
        """Открывает окно «ollama signin»: там ссылка для входа в бесплатный аккаунт (для веб-поиска)."""
        exe = self.cli()
        if not exe:
            raise FileNotFoundError("Ollama не установлена")
        if IS_WINDOWS:
            subprocess.Popen(["cmd", "/k", str(exe), "signin"], creationflags=0x00000010)  # CREATE_NEW_CONSOLE
        else:
            subprocess.Popen([str(exe), "signin"])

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
    def complete(self, system: str, user: str, max_tokens: int = 300) -> str:
        """Один короткий запрос без инструментов и истории (перевод и т.п.)."""
        body = {"model": self.cfg.get("llm_model"), "stream": False, "think": False,
                "keep_alive": self.cfg.get("llm_keep_alive") or "10m",
                "options": {"temperature": 0.2, "num_ctx": NUM_CTX, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        r = requests.post(self.url + "/api/chat", json=body, timeout=(5, 300))
        if r.status_code == 400 and "think" in r.text:
            body.pop("think")
            r = requests.post(self.url + "/api/chat", json=body, timeout=(5, 300))
        r.raise_for_status()
        return ((r.json().get("message") or {}).get("content") or "").strip()

    def capabilities(self, model: str = "") -> list:
        """Что умеет модель: ["completion", "tools", "vision", ...] (по ответу Ollama /api/show)."""
        try:
            r = requests.post(self.url + "/api/show", json={"model": model or self.cfg.get("llm_model")}, timeout=10)
            return list(r.json().get("capabilities") or []) if r.ok else []
        except Exception:  # noqa: BLE001
            return []

    def vision_model(self) -> str:
        return (self.cfg.get("vision_model") or "").strip() or self.cfg.get("llm_model")

    def see(self, png_b64: str, question: str, max_tokens: int = 600) -> str:
        """Ответ модели по скриншоту (картинка уходит только в локальную Ollama)."""
        model = self.vision_model()
        if "vision" not in self.capabilities(model):
            return (f"модель {model} не умеет смотреть на картинки — в настройках («Мозг» → «Зрение») "
                    "нужна модель с поддержкой изображений")
        body = {"model": model, "stream": False, "keep_alive": self.cfg.get("llm_keep_alive") or "10m",
                "options": {"temperature": 0.2, "num_ctx": NUM_CTX, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": "Ты смотришь на скриншот экрана пользователя. Отвечай по-русски, "
                              "кратко и по делу. Если на экране ошибка — перепиши её ключевую строку и объясни причину "
                              "и как исправить."},
                             {"role": "user", "content": question or "Что на экране?", "images": [png_b64]}]}
        for think in (False, None):
            if think is not None:
                body["think"] = think
            else:
                body.pop("think", None)
            t = time.time()
            r = requests.post(self.url + "/api/chat", json=body, timeout=(5, 300))
            if r.status_code == 400 and "think" in r.text and think is not None:
                continue
            r.raise_for_status()
            log.get().info("зрение: %.1f с", time.time() - t)
            return ((r.json().get("message") or {}).get("content") or "").strip() or "ничего не разобрал"
        return "не получилось"

    def warm_up(self):
        """Заранее загрузить модель в видеопамять, чтобы первый ответ был быстрым."""
        try:
            t = time.time()
            requests.post(self.url + "/api/generate", json={"model": self.cfg.get("llm_model"), "prompt": "",
                                                            "keep_alive": self.cfg.get("llm_keep_alive") or "10m",
                                                            "options": {"num_ctx": NUM_CTX}},
                          timeout=(5, 300))
            log.get().info("мозг загружен в память за %.1f с", time.time() - t)
        except Exception as e:  # noqa: BLE001
            log.get().info("warm up: %s", e)

    def _body(self, msgs, think=True, mode="voice"):
        tools = tools_for(self.cfg)
        b = {"model": self.cfg.get("llm_model"), "messages": msgs, "tools": tools, "stream": True,
             "keep_alive": self.cfg.get("llm_keep_alive") or "10m",
             "options": {"temperature": 0.7, "num_ctx": NUM_CTX, "num_predict": 1500 if mode == "chat" else 400}}
        if think:
            b["think"] = False  # без «размышлений» — иначе ответ ждать в разы дольше
        return b

    def _stream(self, msgs, on_sentence=None, mode="voice", on_piece=None):
        """Один запрос к Ollama потоком. Возвращает (текст, вызовы инструментов, размышления, статистика)."""
        for think in (True, False):
            r = requests.post(self.url + "/api/chat", json=self._body(msgs, think, mode), stream=True, timeout=(5, 300))
            if r.status_code == 400 and think and "think" in r.text:
                r.close()
                continue
            break
        with r:
            r.raise_for_status()
            content, thinking, calls, stats, buf = "", "", [], {}, ""
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise RuntimeError(d["error"])
                m = d.get("message") or {}
                thinking += m.get("thinking") or ""
                if m.get("tool_calls"):
                    calls.extend(m["tool_calls"])
                piece = m.get("content") or ""
                if piece:
                    content += piece
                    if on_piece:
                        on_piece(piece)
                    if on_sentence and not calls:
                        buf += piece
                        while True:  # отдаём готовые предложения сразу — голос начинает говорить раньше
                            mm = re.search(r"[.!?…]+[»\")]*\s", buf)
                            if not mm or mm.end() < 15:
                                break
                            on_sentence(buf[:mm.end()].strip())
                            buf = buf[mm.end():]
                if d.get("done"):
                    stats = d
            if on_sentence and buf.strip() and not calls:
                on_sentence(buf.strip())
        return content.strip(), calls, thinking, stats

    def reset(self):
        self.history = []

    def system_prompt(self, gpu_name="NVIDIA", mode="voice"):
        key = self.cfg.get("llm_persona") or "movie"
        persona = PERSONAS.get(key, PERSONAS["movie"])[1].format(address=self.cfg.get("address") or "сэр")
        city = (self.cfg.get("home_city") or "").strip()
        mem = self.memory.prompt_block() if self.memory else ""
        p = BASE.format(persona=persona, now=now_text(), gpu=gpu_name,
                        city=f" Город пользователя: {city}." if city else "", memory=mem)
        return p + "\n" + (CHAT_RULES if mode == "chat" else VOICE_RULES)

    def chat(self, text: str, run_tool, gpu_name: str = "NVIDIA", on_tool=None, on_sentence=None, mode="voice",
             on_piece=None) -> str:
        """Отправляет фразу, выполняет инструменты, возвращает полный текст ответа.

        on_sentence(текст) вызывается для каждого готового предложения, пока ответ ещё пишется.
        """
        if mode == "voice" and time.time() - self.last_use > 300:
            self.history = []  # через 5 минут тишины начинаем голосовой разговор заново
        self.last_use = time.time()
        turn = next(_TURNS)
        sys_msg = {"role": "system", "content": self.system_prompt(gpu_name, mode)}
        self.history.append({"role": "user", "content": text})
        self.history = self.history[-(30 if mode == "chat" else 12):]
        msgs = [sys_msg] + self.history
        spoken = []
        for _ in range(6):
            t0 = time.time()
            content, calls, thinking, st = self._stream(msgs, (lambda s: (spoken.append(s), on_sentence(s))) if on_sentence else None,
                                                        mode, on_piece)
            ns = 1e9
            log.get().info("мозг: %.1f с (загрузка %.1f с, prompt %s ток., ответ %s ток. за %.1f с, размышления %d симв., инструменты %d)",
                           time.time() - t0, (st.get("load_duration") or 0) / ns, st.get("prompt_eval_count"),
                           st.get("eval_count"), (st.get("eval_duration") or 0) / ns, len(thinking), len(calls))
            if not calls:
                self.history.append({"role": "assistant", "content": content})
                return content
            msgs.append({"role": "assistant", "content": content, "tool_calls": calls})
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
                    result = run_tool(name, dict(args, _turn=turn))
                except Exception as e:  # noqa: BLE001
                    result = f"ошибка: {e}"
                log.get().info("tool %s(%s) -> %s", name, args, result)
                msgs.append({"role": "tool", "content": str(result), "tool_name": name})
        return "Готово."
