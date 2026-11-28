"""Распознавание речи: faster-whisper (Whisper от OpenAI), локально — на процессоре или видеокарте."""
import os
import threading
import time

import numpy as np

from . import gpu_pack, log
from .downloads import hf_snapshot
from .paths import models_dir
from .text import is_hallucination

MODELS = {
    "small": ("Systran/faster-whisper-small", "Быстрая (~0.5 ГБ)"),
    "medium": ("Systran/faster-whisper-medium", "Точнее (~1.5 ГБ)"),
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "Лучшая, для видеокарты (~1.6 ГБ)"),
    "tiny": ("Systran/faster-whisper-tiny", "Крошечная, для проверки"),
}

# Подсказка Whisper: так он чаще пишет «Джарвис» и названия программ правильно.
PROMPT = ("Джарвис, открой Steam. Джарвис, громкость 50. Джарвис, сколько времени? "
          "Джарвіс, відкрий Discord. Поставь таймер на 5 минут.")


def model_dir(name: str):
    return models_dir() / "whisper" / name


def is_downloaded(name: str) -> bool:
    return (model_dir(name) / ".complete").exists()


def download(name: str, progress=None, cancel=None):
    repo = MODELS[name][0]
    return hf_snapshot(repo, model_dir(name), progress, cancel)


class STT:
    def __init__(self, cfg):
        self.cfg = cfg
        self.model = None
        self.loaded_name = ""
        self.device = ""
        self.error = ""
        self.lock = threading.Lock()

    def load(self, progress=None, name=None):
        """Загружает модель (скачивает при первом запуске). name — загрузить именно эту, а не из настроек."""
        name = name or self.cfg.get("stt_model")
        if name not in MODELS:
            name = "small"
        if not is_downloaded(name):
            download(name, progress)
        want = self.cfg.get("stt_device")
        from faster_whisper import WhisperModel

        attempts = []
        if want in ("auto", "cuda"):
            gpu_pack.activate()
            if want == "cuda" or gpu_pack.installed():
                attempts.append(("cuda", "float16"))
        attempts.append(("cpu", "int8"))
        last = None
        for device, ctype in attempts:
            try:
                t = time.time()
                threads = max(2, min(8, (os.cpu_count() or 4) - 2))
                m = WhisperModel(str(model_dir(name)), device=device, compute_type=ctype, cpu_threads=threads)
                # пробный прогон: на видеокарте ошибки CUDA вылезают только тут
                list(m.transcribe(np.zeros(16000, dtype=np.float32), language="ru", beam_size=1)[0])
                with self.lock:
                    self.model, self.loaded_name, self.device = m, name, device
                self.error = ""
                log.get().info("whisper %s on %s (%s) loaded in %.1fs", name, device, ctype, time.time() - t)
                return
            except Exception as e:  # noqa: BLE001
                last = e
                log.get().warning("whisper %s on %s failed: %s", name, device, e)
        self.error = f"Не удалось загрузить распознавание речи: {last}"
        raise RuntimeError(self.error)

    def transcribe(self, audio: np.ndarray, prompt_extra: str = "", language: str = "") -> str:
        """language — разово другой язык (переводчик: «pl», «en» или «auto»), иначе из настроек."""
        return self.transcribe_info(audio, prompt_extra, language)[0]

    def transcribe_info(self, audio: np.ndarray, prompt_extra: str = "", language: str = ""):
        """(текст, язык, который услышал Whisper)."""
        with self.lock:
            m = self.model
        if m is None:
            return "", ""
        lang = language or self.cfg.get("stt_language")
        lang = None if lang == "auto" else lang
        beam = 3 if self.device == "cuda" else 2
        segs, info = m.transcribe(
            audio, language=lang, beam_size=beam, temperature=0.0, condition_on_previous_text=False,
            initial_prompt=None if language else (PROMPT + " " + prompt_extra).strip(), vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400}, no_speech_threshold=0.6, without_timestamps=True,
        )
        parts = []
        for s in segs:
            if s.no_speech_prob > 0.7 or s.avg_logprob < -1.2:
                continue
            parts.append(s.text.strip())
        text = " ".join(p for p in parts if p).strip()
        heard = getattr(info, "language", "") or (lang or "")
        if is_hallucination(text):
            return "", heard
        # Whisper иногда «дописывает» нашу подсказку — такие куски выкидываем.
        if text and not language and text in PROMPT:
            return "", heard
        return text, heard
