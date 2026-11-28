"""Микрофон и динамики: выбор устройств, непрерывное прослушивание, нарезка речи на фразы."""
import collections
import queue
import threading
import time

import numpy as np

from . import log

SR = 16000
FRAME = 480  # 30 мс


class Segmenter:
    """Принимает кадры по 30 мс, отдаёт готовые фразы (numpy float32, 16 кГц).

    Порог речи = уровень шума комнаты × коэффициент. Шум считается как «тихий» процентиль громкости
    за последние ~4 секунды, поэтому постоянный гул (вентилятор, игра) не считается бесконечной речью.
    """

    def __init__(self, sensitivity: int = 5, end_ms: int = 800, max_s: float = 12.0, min_ms: int = 300):
        self.set_sensitivity(sensitivity)
        self.end_frames = max(1, end_ms // 30)
        self.max_frames = int(max_s * 1000 / 30)
        self.min_frames = max(1, min_ms // 30)
        self.noise = 0.004
        self.level = 0.0
        self.hist = collections.deque(maxlen=133)  # ~4 с
        self._n = 0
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

    def _update_noise(self, rms):
        self.hist.append(rms)
        self._n += 1
        if len(self.hist) == 15:  # первые полсекунды — просто меряем шум комнаты
            self.noise = float(np.percentile(self.hist, 30))
        elif self._n % 5 == 0 and len(self.hist) >= 20:
            floor = float(np.percentile(self.hist, 15))
            self.noise += (floor - self.noise) * 0.5

    def feed(self, frame: np.ndarray):
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64)))) + 1e-9
        self._update_noise(rms)
        thr = self.threshold
        self.level = min(1.0, rms / (thr * 3))
        out = None
        if len(self.hist) < 15:
            self.pre.append(frame)
            return None
        if not self.in_speech:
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


# --- Устройства -------------------------------------------------------------------------------------
# MME обрезает названия до 31 символа, зато сам подстраивает частоту. WASAPI даёт полные названия.
# Показываем полные (WASAPI), открываем через MME-двойника, а если его нет — через WASAPI на его частоте.

_SKIP_NAMES = ("Microsoft Sound Mapper", "Переназначение звуковых", "Первичный драйвер", "Primary Sound")


def _apis(sd):
    apis = sd.query_hostapis()
    mme = next((i for i, a in enumerate(apis) if "MME" in a["name"]), None)
    was = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
    return mme, was


def devices(kind: str):
    """kind = "in" / "out" → [{"name", "index", "rate", "api"}] без дублей."""
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        mme, was = _apis(sd)
        ch = "max_input_channels" if kind == "in" else "max_output_channels"
        primary = was if was is not None else mme
        out, seen = [], set()
        for i, d in enumerate(devs):
            if d[ch] <= 0 or (primary is not None and d["hostapi"] != primary):
                continue
            name = d["name"].strip()
            if name in seen or any(s in name for s in _SKIP_NAMES):
                continue
            seen.add(name)
            out.append({"name": name, "index": i, "rate": int(d["default_samplerate"]), "api": "wasapi" if primary == was else "mme"})
        return out
    except Exception as e:  # noqa: BLE001
        log.get().warning("devices %s: %s", kind, e)
        return []


def list_inputs():
    return [d["name"] for d in devices("in")]


def list_outputs():
    return [d["name"] for d in devices("out")]


def resolve(kind: str, name: str):
    """Название устройства → (индекс для sounddevice или None, частота или None — любая).

    Пустое имя — устройство Windows по умолчанию.
    """
    if not name:
        return None, None
    import sounddevice as sd
    devs = sd.query_devices()
    mme, was = _apis(sd)
    ch = "max_input_channels" if kind == "in" else "max_output_channels"
    for i, d in enumerate(devs):  # MME-двойник: его имя — начало полного имени
        dn = d["name"].strip()
        if mme is not None and d["hostapi"] == mme and d[ch] > 0 and dn and (name == dn or name.startswith(dn)):
            return i, None
    for i, d in enumerate(devs):
        if d[ch] > 0 and d["name"].strip() == name:
            return i, int(d["default_samplerate"]) if d["hostapi"] == was else None
    return None, None


def default_name(kind: str) -> str:
    try:
        import sounddevice as sd
        idx = sd.default.device[0 if kind == "in" else 1]
        return sd.query_devices(idx)["name"].strip() if idx is not None and idx >= 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def resample(x: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or len(x) == 0:
        return x
    n = int(round(len(x) * sr_to / sr_from))
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def play(data: np.ndarray, sr: int, cfg=None):
    """Проиграть звук на выбранных в настройках наушниках/колонках."""
    import sounddevice as sd
    name = (cfg.get("out_device") if cfg else "") or ""
    try:
        dev, need = resolve("out", name)
    except Exception:  # noqa: BLE001
        dev, need = None, None
    if need and need != sr:
        data, sr = resample(data, sr, need), need
    try:
        sd.play(data, sr, device=dev)
    except Exception as e:  # noqa: BLE001
        if dev is None:
            raise
        log.get().warning("вывод на «%s» не удался (%s) — играю на устройстве по умолчанию", name, e)
        sd.play(data, sr)
    return len(data) / sr


class MicWorker(threading.Thread):
    """Поток микрофона. Готовые фразы кладёт в self.phrases, уровень громкости — в self.level.

    Когда прослушивание выключено (кнопка «Не слушать»), микрофон закрывается совсем.
    Горячая клавиша может включить его на одну команду (force_listen).
    """

    def __init__(self, cfg):
        super().__init__(name="mic", daemon=True)
        self.cfg = cfg
        self.phrases: queue.Queue = queue.Queue(maxsize=8)
        self.seg = Segmenter(cfg.get("mic_sensitivity"))
        self.level = 0.0
        self.muted_until = 0.0
        self.force_until = 0.0
        self.running = True
        self.error = ""
        self.device_name = ""
        self.is_open = False
        self.opened_at = 0.0
        self.peak = 0.0            # самый громкий кадр с момента открытия
        self.silent = False        # микрофон присылает полную тишину (выключен?)
        self._stat_peak, self._stat_phrases, self._stat_t = 0.0, 0, 0.0
        self.capturing = False     # «держи и говори»: пишем всё подряд, без нарезки на фразы
        self._cap = []
        self._restart = threading.Event()
        self._frames: queue.Queue = queue.Queue(maxsize=200)
        cfg.on_change(self._on_cfg)

    def _on_cfg(self, k, v):
        if k == "mic_sensitivity":
            self.seg.set_sensitivity(v)
        elif k in ("mic_device", "listening"):
            self._restart.set()

    def active(self) -> bool:
        return bool(self.cfg.get("listening")) or time.time() < self.force_until

    def force_listen(self, seconds: float):
        self.force_until = time.time() + seconds
        self._restart.set()

    def capture_start(self):
        self._cap = []
        self.muted_until = 0.0
        self.seg.reset()
        self.capturing = True
        if not self.is_open:
            self.force_listen(120)

    def capture_stop(self) -> np.ndarray:
        self.capturing = False
        cap, self._cap = self._cap, []
        return np.concatenate(cap).astype(np.float32) if cap else np.zeros(0, dtype=np.float32)

    def mute_for(self, seconds: float):
        self.muted_until = max(self.muted_until, time.time() + seconds)

    def unmute_after(self, seconds: float):
        self.muted_until = time.time() + seconds

    def _open(self, sd):
        want = self.cfg.get("mic_device") or ""
        dev, need = resolve("in", want)
        if want and dev is None:
            log.get().warning("микрофон «%s» не найден — беру микрофон по умолчанию", want)

        def cb(indata, frames, t, status):  # noqa: ARG001
            try:
                self._frames.put_nowait(indata[:, 0].copy())
            except queue.Full:
                pass

        rates = [need] if need else [SR, None]
        last = RuntimeError("нет микрофона")
        for rate in rates:
            try:
                info = sd.query_devices(dev if dev is not None else sd.default.device[0])
                if rate is None:
                    rate = int(info["default_samplerate"])
                st = sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=int(rate * 0.03), device=dev,
                                    callback=cb)
                st.start()
                self.device_name = info["name"].strip()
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
            if not self.active():
                self.is_open = False
                self.level = 0.0
                self._restart.wait(0.5)
                self._restart.clear()
                continue
            try:
                stream, rate = self._open(sd)
                self.error = ""
                self.is_open = True
                log.get().info("mic: %s @ %d Hz", self.device_name, rate)
            except Exception as e:  # noqa: BLE001
                self.error = "Не могу открыть микрофон"
                self.is_open = False
                log.get().warning("mic open failed: %s", e)
                self._restart.wait(3)
                self._restart.clear()
                continue
            self._restart.clear()
            self.seg.reset()
            self.opened_at = self._stat_t = time.time()
            self.peak, self.silent, self._stat_peak, self._stat_phrases = 0.0, False, 0.0, 0
            while not self._frames.empty():
                self._frames.get_nowait()
            carry = np.zeros(0, dtype=np.float32)
            try:
                while self.running and not self._restart.is_set() and self.active():
                    try:
                        chunk = self._frames.get(timeout=1.0)
                    except queue.Empty:
                        if not stream.active:
                            raise RuntimeError("микрофон отключился")
                        continue
                    if rate != SR:
                        chunk = resample(chunk, rate, SR)
                    carry = np.concatenate([carry, chunk])
                    while len(carry) >= FRAME:
                        frame, carry = carry[:FRAME], carry[FRAME:]
                        if self.capturing:
                            self._cap.append(frame)
                            self.level = min(1.0, float(np.sqrt(np.mean(np.square(frame)))) * 12)
                            continue
                        if time.time() < self.muted_until:
                            self.seg.reset()
                            self.level = 0.0
                            continue
                        phrase = self.seg.feed(frame)
                        self.level = self.seg.level
                        self._stats(frame, phrase)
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
                self.is_open = False
                self.level = 0.0

    def _stats(self, frame, phrase):
        pk = float(np.max(np.abs(frame))) if len(frame) else 0.0
        self.peak = max(self.peak, pk)
        self._stat_peak = max(self._stat_peak, pk)
        if phrase is not None:
            self._stat_phrases += 1
        now = time.time()
        if not self.silent and now - self.opened_at > 20 and self.peak < 1e-5:
            self.silent = True
            self.error = f"Микрофон «{self.device_name}» присылает полную тишину — он выключен (кнопка на микрофоне или в Windows)?"
            log.get().warning(self.error)
        elif self.silent and pk >= 1e-5:
            self.silent = False
            self.error = ""
            log.get().info("микрофон ожил: звук пошёл")
        if now - self._stat_t >= 300:  # раз в 5 минут — сводка для журнала (без звука и текста)
            log.get().info("mic stats 5 мин: пик %.4f, шум %.4f, порог %.4f, фраз %d", self._stat_peak, self.seg.noise,
                           self.seg.threshold, self._stat_phrases)
            self._stat_peak, self._stat_phrases, self._stat_t = 0.0, 0, now

    def stop(self):
        self.running = False


def scan_inputs(seconds: float = 5.0, progress=None):
    """Слушает все микрофоны сразу и возвращает [(название, громкость 0..1)] — самый громкий первым.

    Нужно говорить во время проверки: так находим микрофон, который тебя слышит.
    """
    import sounddevice as sd
    devs = devices("in")
    streams, peaks = [], {}
    for d in devs:
        name = d["name"]
        try:
            idx, need = resolve("in", name)
            info = sd.query_devices(idx)
            rate = need or int(info["default_samplerate"])
            peaks[name] = 0.0

            def cb(indata, frames, t, status, _n=name):  # noqa: ARG001
                r = float(np.sqrt(np.mean(np.square(indata[:, 0], dtype=np.float64))))
                if r > peaks[_n]:
                    peaks[_n] = r

            st = sd.InputStream(samplerate=rate, channels=1, dtype="float32", device=idx, callback=cb)
            st.start()
            streams.append(st)
        except Exception as e:  # noqa: BLE001
            log.get().info("scan: %s не открылся: %s", name, e)
    t0 = time.time()
    while time.time() - t0 < seconds:
        if progress:
            progress((time.time() - t0) / seconds)
        time.sleep(0.1)
    for st in streams:
        try:
            st.stop()
            st.close()
        except Exception:  # noqa: BLE001
            pass
    res = sorted(((n, min(1.0, p * 8)) for n, p in peaks.items()), key=lambda x: -x[1])
    log.get().info("scan: %s", [(n, round(p, 3)) for n, p in res])
    return res


def normalize_phrase(x: np.ndarray, target: float = 0.6, max_gain: float = 20.0) -> np.ndarray:
    """Тихую фразу делаем громче (Whisper лучше слышит), громкую не трогаем."""
    pk = float(np.max(np.abs(x))) if len(x) else 0.0
    if pk <= 1e-6:
        return x
    g = min(max_gain, target / pk)
    return (x * g).astype(np.float32) if g > 1.05 else x


_CFG = None


def set_output_config(cfg):
    global _CFG
    _CFG = cfg


def beep(kind: str = "start"):
    """Короткий звук «слушаю» / «готово» (генерируем сами, без файлов)."""
    try:
        sr = 24000
        if kind == "start":
            tones = [(880, 0.06), (1320, 0.08)]
        elif kind == "error":
            tones = [(300, 0.15)]
        elif kind == "off":
            tones = [(1320, 0.06), (660, 0.1)]
        else:
            tones = [(1320, 0.05), (880, 0.07)]
        parts = []
        for f, d in tones:
            t = np.arange(int(sr * d)) / sr
            env = np.minimum(1, np.minimum(t / 0.01, (d - t) / 0.02))
            parts.append(0.18 * np.sin(2 * np.pi * f * t) * env)
        play(np.concatenate(parts).astype(np.float32), sr, _CFG)
    except Exception:  # noqa: BLE001
        pass
