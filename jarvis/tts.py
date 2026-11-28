"""Голос Джарвиса: Piper (быстрый нейросетевой синтез речи, работает без интернета)."""
import queue
import threading
import time

import numpy as np

from . import log
from .audio import play
from .downloads import download, hf_url
from .paths import models_dir
from .text import clean_for_speech

VOICES = {
    "ru_RU-dmitri-medium": ("ru/ru_RU/dmitri/medium", "Дмитрий (мужской)"),
    "ru_RU-denis-medium": ("ru/ru_RU/denis/medium", "Денис (мужской)"),
    "ru_RU-ruslan-medium": ("ru/ru_RU/ruslan/medium", "Руслан (мужской)"),
    "ru_RU-irina-medium": ("ru/ru_RU/irina/medium", "Ирина (женский)"),
}
REPO = "rhasspy/piper-voices"


def voice_path(name: str):
    return models_dir() / "voices" / f"{name}.onnx"


def is_downloaded(name: str) -> bool:
    p = voice_path(name)
    return p.exists() and p.with_suffix(".onnx.json").exists()


def download_voice(name: str, progress=None, cancel=None):
    sub = VOICES[name][0]
    p = voice_path(name)
    download(hf_url(REPO, f"{sub}/{name}.onnx.json"), p.with_suffix(".onnx.json"), None, cancel)
    download(hf_url(REPO, f"{sub}/{name}.onnx"), p, progress, cancel)
    return p


class TTS(threading.Thread):
    """Очередь фраз. on_start/on_end — чтобы микрофон не слышал самого Джарвиса."""

    def __init__(self, cfg, on_start=None, on_end=None):
        super().__init__(name="tts", daemon=True)
        self.cfg = cfg
        self.q: queue.Queue = queue.Queue()
        self.voice = None
        self.voice_name = ""
        self.on_start = on_start
        self.on_end = on_end
        self.speaking = False
        self.error = ""
        self._stop_now = threading.Event()
        self._lock = threading.Lock()

    def load(self, progress=None):
        name = self.cfg.get("tts_voice")
        if name not in VOICES:
            name = "ru_RU-dmitri-medium"
        if not is_downloaded(name):
            download_voice(name, progress)
        from piper import PiperVoice
        v = PiperVoice.load(str(voice_path(name)))
        with self._lock:
            self.voice, self.voice_name = v, name
        self.error = ""
        log.get().info("piper voice %s loaded", name)

    def synth(self, text: str):
        """Текст → (int16 numpy, частота)."""
        with self._lock:
            v = self.voice
        if v is None:
            return None, 0
        try:
            from piper import SynthesisConfig
            speed = float(self.cfg.get("tts_speed") or 1.0)
            conf = SynthesisConfig(length_scale=1.0 / max(0.5, min(2.0, speed)), volume=1.0)
            chunks = list(v.synthesize(text, syn_config=conf))
        except ImportError:  # старый piper
            chunks = list(v.synthesize(text))
        if not chunks:
            return None, 0
        audio = np.concatenate([c.audio_int16_array for c in chunks])
        return audio, chunks[0].sample_rate

    def say(self, text: str):
        t = clean_for_speech(text)
        if t:
            self.q.put(t)

    def stop_speaking(self):
        self._stop_now.set()
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    def run(self):
        import sounddevice as sd
        while True:
            text = self.q.get()
            if text is None:
                return
            if not self.cfg.get("tts_enabled"):
                continue
            self._stop_now.clear()
            try:
                audio, sr = self.synth(text)
                if audio is None or self._stop_now.is_set():
                    continue
                vol = float(self.cfg.get("tts_volume") or 0.9)
                data = (audio.astype(np.float32) / 32768.0) * vol
                # немного тишины в начале, чтобы не «съедалось» первое слово на Bluetooth-наушниках
                data = np.concatenate([np.zeros(int(sr * 0.08), dtype=np.float32), data])
                self.speaking = True
                if self.on_start:
                    self.on_start(len(data) / sr)
                dur = play(data, sr, self.cfg)
                end = time.time() + dur + 0.5
                while time.time() < end and not self._stop_now.is_set():
                    time.sleep(0.05)
                    try:
                        if not sd.get_stream().active:
                            break
                    except Exception:  # noqa: BLE001
                        break
                if self._stop_now.is_set():
                    sd.stop()
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
                log.get().warning("tts: %s", e)
            finally:
                if self.speaking:
                    self.speaking = False
                    if self.on_end:
                        self.on_end()
