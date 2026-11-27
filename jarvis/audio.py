"""Микрофон: непрерывно слушает и нарезает речь на фразы (по громкости с подстройкой под шум комнаты)."""
import collections
import queue
import threading
import time

import numpy as np

from . import log

SR = 16000
FRAME = 480  # 30 мс


class Segmenter:
    """Принимает кадры по 30 мс, отдаёт готовые фразы (numpy float32, 16 кГц)."""

    def __init__(self, sensitivity: int = 5, end_ms: int = 800, max_s: float = 15.0, min_ms: int = 300):
        self.set_sensitivity(sensitivity)
        self.end_frames = max(1, end_ms // 30)
        self.max_frames = int(max_s * 1000 / 30)
        self.min_frames = max(1, min_ms // 30)
        self.noise = 0.004
        self.level = 0.0
        self.reset()

    def set_sensitivity(self, s: int):
        s = min(10, max(1, int(s)))
        self.ratio = 4.0 - (s - 1) * 0.27        # 1 → 4.0 (нужно говорить громко), 10 → 1.57
        self.min_abs = 0.006 - (s - 1) * 0.0005  # 1 → 0.006, 10 → 0.0015

    def reset(self):
        self.in_speech = False
        self.buf = []
        self.pre = collections.deque(maxlen=10)
        self.loud_run = 0
        self.silence = 0
        self.voiced = 0

    @property
    def threshold(self):
        return max(self.noise * self.ratio, self.min_abs)

    def feed(self, frame: np.ndarray):
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64)))) + 1e-9
        thr = self.threshold
        self.level = min(1.0, rms / (thr * 3))
        out = None
        if not self.in_speech:
            if rms < thr:
                self.noise += (rms - self.noise) * 0.05
            else:
                self.noise += (rms - self.noise) * 0.002  # постоянный шум (вентилятор, игра) понемногу «привыкаем»
            self.pre.append(frame)
            self.loud_run = self.loud_run + 1 if rms > thr else 0
            if self.loud_run >= 3:
                self.in_speech = True
                self.buf = list(self.pre)
                self.voiced = self.loud_run
                self.silence = 0
        else:
            self.buf.append(frame)
            if rms > thr * 0.7:
                self.silence = 0
                self.voiced += 1
            else:
                self.silence += 1
            if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
                if self.voiced >= self.min_frames:
                    keep = len(self.buf) - max(0, self.silence - 8)  # хвост тишины не нужен
                    out = np.concatenate(self.buf[:keep]).astype(np.float32)
                self.reset()
        return out


def list_inputs():
    """Микрофоны (по одному на устройство, без дублей разных звуковых API)."""
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        apis = sd.query_hostapis()
        mme = next((i for i, a in enumerate(apis) if "MME" in a["name"]), None)
        out = []
        for d in devs:
            if d["max_input_channels"] > 0 and (mme is None or d["hostapi"] == mme):
                name = d["name"]
                if name not in out and "Microsoft Sound Mapper" not in name and "Переназначение звуковых" not in name:
                    out.append(name)
        return out
    except Exception:  # noqa: BLE001
        return []


class MicWorker(threading.Thread):
    """Поток микрофона. Готовые фразы кладёт в self.phrases, уровень громкости — в self.level."""

    def __init__(self, cfg):
        super().__init__(name="mic", daemon=True)
        self.cfg = cfg
        self.phrases: queue.Queue = queue.Queue(maxsize=8)
        self.seg = Segmenter(cfg.get("mic_sensitivity"))
        self.level = 0.0
        self.muted_until = 0.0
        self.running = True
        self.error = ""
        self.device_name = ""
        self._restart = threading.Event()
        self._frames: queue.Queue = queue.Queue(maxsize=200)
        cfg.on_change(self._on_cfg)

    def _on_cfg(self, k, v):
        if k == "mic_sensitivity":
            self.seg.set_sensitivity(v)
        elif k == "mic_device":
            self._restart.set()

    def mute_for(self, seconds: float):
        self.muted_until = max(self.muted_until, time.time() + seconds)

    def unmute_after(self, seconds: float):
        self.muted_until = time.time() + seconds

    def _device_index(self, sd):
        want = self.cfg.get("mic_device") or ""
        if not want:
            return None
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and d["name"] == want:
                return i
        return None

    def _open(self, sd):
        dev = self._device_index(sd)

        def cb(indata, frames, t, status):  # noqa: ARG001
            try:
                self._frames.put_nowait(indata[:, 0].copy())
            except queue.Full:
                pass

        last = RuntimeError("нет микрофона")
        for rate in (SR, None):
            try:
                if rate is None:
                    info = sd.query_devices(dev if dev is not None else sd.default.device[0])
                    rate = int(info["default_samplerate"])
                block = int(rate * 0.03)
                st = sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=block, device=dev, callback=cb)
                st.start()
                info = sd.query_devices(dev if dev is not None else sd.default.device[0])
                self.device_name = info["name"]
                return st, rate
            except Exception as e:  # noqa: BLE001
                last = e
        raise last

    def run(self):
        try:
            import sounddevice as sd
        except Exception as e:  # noqa: BLE001
            self.error = f"Нет звуковой библиотеки: {e}"
            log.get().error(self.error)
            return
        while self.running:
            try:
                stream, rate = self._open(sd)
                self.error = ""
                log.get().info("mic: %s @ %d Hz", self.device_name, rate)
            except Exception as e:  # noqa: BLE001
                self.error = "Не могу открыть микрофон"
                log.get().warning("mic open failed: %s", e)
                time.sleep(3)
                continue
            self._restart.clear()
            carry = np.zeros(0, dtype=np.float32)
            try:
                while self.running and not self._restart.is_set():
                    try:
                        chunk = self._frames.get(timeout=1.0)
                    except queue.Empty:
                        if not stream.active:
                            raise RuntimeError("микрофон отключился")
                        continue
                    if rate != SR:
                        n = int(round(len(chunk) * SR / rate))
                        chunk = np.interp(np.linspace(0, len(chunk) - 1, n), np.arange(len(chunk)), chunk).astype(np.float32)
                    carry = np.concatenate([carry, chunk])
                    while len(carry) >= FRAME:
                        frame, carry = carry[:FRAME], carry[FRAME:]
                        if time.time() < self.muted_until:
                            self.seg.reset()
                            self.level = 0.0
                            continue
                        phrase = self.seg.feed(frame)
                        self.level = self.seg.level
                        if phrase is not None:
                            try:
                                self.phrases.put_nowait(phrase)
                            except queue.Full:
                                try:
                                    self.phrases.get_nowait()
                                except queue.Empty:
                                    pass
                                self.phrases.put_nowait(phrase)
            except Exception as e:  # noqa: BLE001
                self.error = "Микрофон отключился"
                log.get().warning("mic: %s", e)
                time.sleep(1)
            finally:
                try:
                    stream.stop()
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass

    def stop(self):
        self.running = False


def beep(kind: str = "start"):
    """Короткий звук «слушаю» / «готово» (генерируем сами, без файлов)."""
    try:
        import sounddevice as sd
        sr = 24000
        if kind == "start":
            tones = [(880, 0.06), (1320, 0.08)]
        elif kind == "error":
            tones = [(300, 0.15)]
        else:
            tones = [(1320, 0.05), (880, 0.07)]
        parts = []
        for f, d in tones:
            t = np.arange(int(sr * d)) / sr
            env = np.minimum(1, np.minimum(t / 0.01, (d - t) / 0.02))
            parts.append(0.18 * np.sin(2 * np.pi * f * t) * env)
        sd.play(np.concatenate(parts).astype(np.float32), sr)
    except Exception:  # noqa: BLE001
        pass
