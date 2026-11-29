"""Настройки Джарвиса (settings.json в папке данных)."""
import copy
import json
import threading
from pathlib import Path

from .paths import data_dir

DEFAULTS = {
    # Общение
    "address": "сэр",                # как Джарвис обращается к тебе
    "wake_enabled": True,             # слушать слово «Джарвис» всё время
    "wake_words": ["джарвис"],
    "followup_seconds": 6,            # после ответа ещё N секунд можно говорить без «Джарвис»
    "autostart": True,
    "first_run_done": False,
    # Микрофон и звук
    "listening": True,                # False — кнопка «Не слушать»: микрофон закрыт
    "mic_device": "",                 # пусто — микрофон по умолчанию
    "out_device": "",                 # пусто — наушники/колонки по умолчанию
    "mic_sensitivity": 5,             # 1..10
    "show_all_heard": False,          # показывать в HUD всё, что услышал (даже без «Джарвис») — для проверки
    # Распознавание речи
    "stt_model": "small",             # small / medium / large-v3-turbo
    "stt_device": "auto",             # auto / cpu / cuda
    "stt_language": "ru",             # ru / uk / auto
    # Мозг (Ollama)
    "llm_enabled": True,
    "llm_model": "qwen3.5:9b",
    "ollama_url": "http://127.0.0.1:11434",
    "llm_keep_alive": "10m",          # через сколько выгрузить модель из видеопамяти без дела
    "llm_persona": "movie",           # movie / sassy / polite — характер
    "tavily_api_key": "",             # необязательно: свой бесплатный ключ Tavily (1000 поисков в месяц)
    "firecrawl_api_key": "",          # необязательно: свой бесплатный ключ Firecrawl
    "ollama_api_key": "",             # необязательно: ключ ollama.com для веб-поиска (иначе — вход через «ollama signin»)
    "llm_internet": True,             # погода и поиск в интернете для мозга
    "home_city": "",                  # город для «какая погода» без названия города
    "chat_speak": False,              # озвучивать ответы в окне чата
    # Голос
    "tts_enabled": True,
    "tts_voice": "ru_RU-dmitri-medium",
    "tts_speed": 1.0,
    "tts_volume": 0.9,
    # HUD
    "hud_enabled": True,
    "hud_animations": True,
    "hud_opacity": 1.0,
    "hud_screen": 0,
    # Горячие клавиши
    "hotkey_listen": "Ctrl+Alt+J",
    "hotkey_edit": "Ctrl+Alt+H",
    "hotkey_hud": "Ctrl+Alt+K",
    "hotkey_mute": "Ctrl+Alt+M",
    "hotkey_chat": "Ctrl+Alt+C",      # открыть/закрыть чат
    "hotkey_ptt": "Ctrl+Alt+V",       # держать — говорить в чат
    "hotkey_dictate": "Ctrl+Alt+D",   # держать — диктовка в любое окно
    "game_mode": True,                # игра/видео на весь экран — HUD сворачивается
    "game_widgets": ["dialog", "cpu", "gpu"],
    "winterchat_confirm": True,       # переспрашивать перед отправкой сообщения в Winter Chat
    "vision_model": "",               # модель для «посмотри на экран» (пусто — та же, что у мозга)
    "roblox_places": "",              # «Название = ссылка или ID места», по одному в строке
    # Возможности: каждую можно выключить, чтобы не грузить ПК (выключенная не держит потоков и не попадает в мозг)
    "f_vision": True,                 # «что на экране», перевод текста с экрана
    "f_translate": True,              # переводчик голосом
    "f_news": True,                   # брифинг и новости
    "f_winterchat": True,             # следить за Winter Chat и писать друзьям
    "f_dictate": True,                # диктовка Ctrl+Alt+D
    "f_dev": True,                    # Unity и Roblox
    "f_steam": True,                  # Steam: часы, скидки, загрузки
    "f_files": True,                  # поиск файлов, разбор Загрузок, место на диске
    "f_scenarios": True,              # свои сценарии
    "f_remote": False,                # управление ПК через личный чат «Джарвис» в Winter Chat
    "remote_chat_id": "",
    "scenarios": [],                  # [{"name", "phrases": [...], "steps": [{"do", "arg"}]}]
    # Перевод в реальном времени (окно HUD)
    "live_on": False,
    "live_source": "pc",              # mic / pc / screen
    "live_dub": False,                # переозвучка русским голосом
    "live_duck": True,                # приглушать звук игры/видео, пока говорит переозвучка
    "live_interval": 4,               # текст на экране: раз в N секунд
    "live_region": [],                # [x, y, w, h] — часть экрана; пусто — весь экран
    "live_geo": [],                   # положение и размер окна перевода
    "hotkey_live": "Ctrl+Alt+T",
    # Клипы из игр: последние N секунд экрана и звука по горячей клавише
    "f_clips": False,                 # запись в фоне (кольцевой буфер) — выключено, пока не включишь
    "clips_seconds": 30,              # 15 / 30 / 60 / 120
    "clips_fps": 60,
    "clips_audio": True,              # звук ПК (что играет в колонках/наушниках)
    "clips_monitor": 0,               # какой монитор писать (0 — основной)
    "clips_send": True,               # сразу кидать в Winter Chat
    "clips_chat_id": "",              # куда (пусто — личная группа «Джарвис»)
    "clips_chat_name": "",
    "hotkey_clip": "Ctrl+Alt+R",
    "clips_dota": "multi",            # авто-клипы в Доте: all — каждый килл, multi — серии и победа, off
    "clips_dota_send": False,         # авто-клипы тоже кидать в Winter Chat
    # Статус «во что играю» в Winter Chat
    "f_presence": True,
    "presence_prev": {},
    # Голос Silero (живее, ставится отдельно)
    "tts_engine": "piper",            # piper / silero
    "silero_speaker": "aidar",
}


class Config:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else data_dir() / "settings.json"
        self._lock = threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        self._listeners = []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    self.data[k] = v
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 — битый файл: начинаем с настроек по умолчанию
            pass

    def get(self, key, default=None):
        with self._lock:
            if key in self.data:
                return self.data[key]
        return DEFAULTS.get(key, default)

    def set(self, key, value, save=True):
        with self._lock:
            old = self.data.get(key)
            self.data[key] = value
        if save:
            self.save()
        if old != value:
            for fn in list(self._listeners):
                try:
                    fn(key, value)
                except Exception:  # noqa: BLE001
                    pass

    def on_change(self, fn):
        self._listeners.append(fn)

    def save(self):
        with self._lock:
            text = json.dumps(self.data, ensure_ascii=False, indent=1)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.path)


class JsonStore:
    """Простое хранилище словаря в JSON (раскладка HUD и т.п.)."""

    def __init__(self, name: str):
        self.path = data_dir() / name

    def load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def save(self, d: dict):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
