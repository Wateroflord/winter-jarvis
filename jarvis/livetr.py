"""Перевод в реальном времени: речь вокруг (микрофон), звук ПК (видео, игры, Discord) или текст на экране.

Перевод на русский показывается в отдельном окне HUD и, если включено, озвучивается русским голосом
(переозвучка) — звук игры/видео на это время приглушается. Пока режим выключен, ничего не работает и не
грузит ПК.
"""
import hashlib
import threading
import time

import numpy as np

from . import log
from .audio import Segmenter, normalize_phrase, resample

OWN_LANGS = ("ru", "uk")  # свою речь не переводим
SOURCES = {"mic": "Речь вокруг (микрофон)", "pc": "Звук ПК (видео, игры, Discord)", "screen": "Текст на экране"}

SCREEN_PROMPT = ("Найди на картинке весь текст, который не на русском, и переведи его на русский. Ответь ТОЛЬКО переводом, "
                 "строками, без пояснений и без исходного текста. Если такого текста нет — ответь одним словом: нет")


def loopback_error(e) -> str:
    """Понятный текст ошибки захвата звука ПК."""
    t = str(e)
    if "0x80070490" in t or "0x88890004" in t:
        return "Не нашёл колонки или наушники — подключи их и включи перевод заново."
    if "No module" in t:
        return "Нет модуля захвата звука — переустанови Джарвиса через Winter Hub."
    return f"Не могу слушать звук ПК: {t}"


def loopback_frames(stop: threading.Event, on_frame, frame=480):
    """Звук, который сейчас играет на ПК (WASAPI loopback), кадрами по 30 мс, 16 кГц, моно."""
    import soundcard as sc
    spk = sc.default_speaker()
    mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
    sr = 48000
    with mic.recorder(samplerate=sr, channels=2, blocksize=1024) as rec:
        rest = np.zeros(0, dtype=np.float32)
        while not stop.is_set():
            data = rec.record(numframes=sr // 10)  # 100 мс
            mono = data.mean(axis=1).astype(np.float32) if data.ndim == 2 else data.astype(np.float32)
            rest = np.concatenate([rest, resample(mono, sr, 16000)])
            while len(rest) >= frame:
                on_frame(rest[:frame])
                rest = rest[frame:]


class LiveTranslator:
    """Источник → (оригинал, перевод) в on_line. Работает только между start() и stop()."""

    def __init__(self, assistant, on_line, on_status=None):
        self.a = assistant
        self.cfg = assistant.cfg
        self.on_line = on_line
        self.on_status = on_status or (lambda s: None)
        self.source = ""
        self._stop = threading.Event()
        self._threads = []
        self._last_img = ""
        self.busy = False

    @property
    def running(self):
        return bool(self.source)

    def start(self, source: str):
        self.stop()
        self.source = source
        self._stop.clear()
        if source == "pc":
            self._spawn(self._run_pc)
        elif source == "screen":
            self._spawn(self._run_screen)
        elif source == "mic":
            self.a.live_mic = self._from_mic  # фразы с микрофона без «Джарвис» идут сюда
            self.on_status("Слушаю речь вокруг…")
        log.get().info("живой перевод: %s", source)

    def stop(self):
        if not self.source:
            return
        self._stop.set()
        self.a.live_mic = None
        for t in self._threads:
            t.join(timeout=2)
        self._threads = []
        log.get().info("живой перевод выключен")
        self.source = ""

    def _spawn(self, fn):
        t = threading.Thread(target=fn, name="live-" + self.source, daemon=True)
        self._threads.append(t)
        t.start()

    # --- перевод одной фразы ---------------------------------------------------------------------
    def _phrase(self, audio, language="auto"):
        if not self.a.ready_stt:
            return
        text, lang = self.a.stt.transcribe_info(normalize_phrase(audio), language=language)
        if not text or lang in OWN_LANGS or len(text) < 2:
            return
        self._emit(text, lang)

    def _emit(self, text, lang=""):
        try:
            tr = self.a.translate(text, "ru")
        except Exception as e:  # noqa: BLE001
            self.on_status(f"Перевод не удался: {e.__class__.__name__}")
            return
        if tr:
            self.on_line(text, tr)
            if self.cfg.get("live_dub") and self.a.ready_tts:
                self.a.dub(tr)

    def _from_mic(self, text, lang):
        """Из главного цикла: распознанная фраза с микрофона на чужом языке (без «Джарвис»)."""
        threading.Thread(target=self._emit, args=(text, lang), daemon=True).start()

    # --- звук ПК ------------------------------------------------------------------------------------
    def _run_pc(self):
        seg = Segmenter(6, end_ms=600, max_s=8.0, min_ms=400)
        queue = []
        lock = threading.Condition()

        def on_frame(fr):
            if self.a.tts.speaking:  # свою переозвучку не слушаем
                return
            ph = seg.feed(fr)
            if ph is not None:
                with lock:
                    queue.append(ph)
                    del queue[:-3]  # не копим отставание: старые фразы выкидываем
                    lock.notify()

        def worker():
            while not self._stop.is_set():
                with lock:
                    if not queue:
                        lock.wait(0.5)
                        continue
                    ph = queue.pop(0)
                try:
                    self._phrase(ph)
                except Exception as e:  # noqa: BLE001
                    log.get().info("живой перевод (звук ПК): %s", e)

        self._spawn(worker)
        self.on_status("Слушаю звук ПК…")
        try:
            loopback_frames(self._stop, on_frame)
        except Exception as e:  # noqa: BLE001
            log.get().warning("loopback: %s", e)
            self.on_status(loopback_error(e))

    # --- текст на экране ------------------------------------------------------------------------
    def _run_screen(self):
        self.on_status("Смотрю на экран…")
        while not self._stop.is_set():
            t0 = time.time()
            try:
                png = self.a.grab_screen(region=self.cfg.get("live_region") or None, hide_live=True)
                h = hashlib.md5(png.encode()).hexdigest() if png else ""
                if png and h != self._last_img:
                    self._last_img = h
                    out = self.a.llm.see(png, SCREEN_PROMPT, max_tokens=500)
                    if out and out.strip().lower().strip(".") not in ("нет", "no"):
                        self.on_line("", out.strip())
                        if self.cfg.get("live_dub") and self.a.ready_tts:
                            self.a.dub(out.strip())
            except Exception as e:  # noqa: BLE001
                log.get().info("живой перевод (экран): %s", e)
            wait = max(1.0, float(self.cfg.get("live_interval") or 4)) - (time.time() - t0)
            self._stop.wait(max(0.5, wait))
