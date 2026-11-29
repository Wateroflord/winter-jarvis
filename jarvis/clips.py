"""Клипы из игр (как ShadowPlay / Medal): Джарвис всё время пишет экран в кольцевой буфер,
а по горячей клавише сохраняет последние N секунд со звуком ПК и кидает в Winter Chat.

Экран пишет ffmpeg (захват ddagrab + кодек видеокарты NVENC/AMF, почти без нагрузки) кусками по 2 секунды,
старые куски перезаписываются. Звук ПК (WASAPI loopback) Джарвис держит в памяти сам.
ffmpeg скачивается один раз при включении клипов.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import time
import wave
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np

from . import log
from .paths import IS_WINDOWS, data_dir, sub

SEG = 2  # секунд в одном куске
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW — без чёрного окна консоли
FFMPEG_URLS = [
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
]
AUDIO_RATE = 48000


# ─────────────────────────── чистая логика (тесты) ───────────────────────────

def wrap_for(seconds: int) -> int:
    """Сколько кусков держать по кругу: на клип и ещё запас 10 секунд."""
    return int(seconds) // SEG + 5


def pick_segments(files, now: float, seconds: int):
    """files — [(путь, время изменения)]. Последние куски, покрывающие [seconds] секунд, по порядку.
    Время изменения куска — его конец (ffmpeg дописывает кусок, пока он идёт)."""
    fresh = sorted((f for f in files if f[1] >= now - seconds - 3 * SEG), key=lambda f: f[1], reverse=True)
    need = -(-int(seconds) // SEG) + 1  # с запасом на недописанный последний кусок
    out = fresh[:need]
    return sorted(out, key=lambda f: f[1])


def clip_duration(chosen, now: float) -> float:
    """Примерная длина склеенного видео (секунды) — столько же звука берём из буфера."""
    if not chosen:
        return 0.0
    return max(0.0, now - (chosen[0][1] - SEG))


def encoders(fps: int):
    """Кодеки по порядку: видеокарта NVIDIA, AMD, иначе процессор (x264, 30 к/с)."""
    g = str(fps * SEG)
    return [
        ("NVENC", fps, ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "14M",
                        "-maxrate", "20M", "-bufsize", "28M", "-g", g, "-forced-idr", "1"]),
        ("AMF", fps, ["-c:v", "h264_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", "14M", "-maxrate", "20M",
                      "-g", g]),
        ("x264", 30, ["-vf", "hwdownload,format=bgra,scale=-2:'min(ih,1080)',format=yuv420p", "-c:v", "libx264",
                      "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "26", "-g", str(30 * SEG)]),
    ]


def record_args(ffmpeg: str, out_dir: Path, seconds: int, fps: int, codec_args, monitor: int = 0):
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "lavfi", "-i", f"ddagrab=output_idx={int(monitor)}:framerate={int(fps)}:draw_mouse=1",
            *codec_args, "-an",
            "-f", "segment", "-segment_time", str(SEG), "-segment_wrap", str(wrap_for(seconds)),
            "-reset_timestamps", "1", "-segment_format", "mpegts", str(Path(out_dir) / "seg_%03d.ts")]


def concat_list(paths) -> str:
    """Список для склейки ffmpeg concat (кавычки в путях экранируются)."""
    return "".join("file '" + str(p).replace("'", "'\\''") + "'\n" for p in paths)


def clip_name(now: datetime, label: str = "") -> str:
    safe = "".join(ch for ch in label if ch not in '\\/:*?"<>|').strip()
    return f"Клип {safe + ' ' if safe else ''}{now:%Y-%m-%d %H-%M-%S}.mp4"


class AudioRing:
    """Последние секунды звука в памяти (стерео, float32)."""

    def __init__(self, seconds: float, rate: int = AUDIO_RATE):
        self.rate = rate
        self.buf = np.zeros((int(seconds * rate), 2), dtype=np.float32)
        self.pos = 0
        self.filled = 0
        self.lock = threading.Lock()

    def add(self, data):
        data = np.asarray(data, dtype=np.float32)
        if data.ndim == 1:
            data = np.stack([data, data], axis=1)
        data = data[:, :2]
        n = len(self.buf)
        if len(data) >= n:
            data = data[-n:]
        with self.lock:
            k = len(data)
            end = self.pos + k
            if end <= n:
                self.buf[self.pos:end] = data
            else:
                cut = n - self.pos
                self.buf[self.pos:] = data[:cut]
                self.buf[:k - cut] = data[cut:]
            self.pos = end % n
            self.filled = min(n, self.filled + k)

    def last(self, seconds: float):
        with self.lock:
            k = min(self.filled, int(seconds * self.rate))
            if k <= 0:
                return np.zeros((0, 2), dtype=np.float32)
            start = (self.pos - k) % len(self.buf)
            if start + k <= len(self.buf):
                return self.buf[start:start + k].copy()
            return np.concatenate([self.buf[start:], self.buf[:k - (len(self.buf) - start)]])


def write_wav(path: Path, data, rate: int = AUDIO_RATE):
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


# ─────────────────────────── ffmpeg ───────────────────────────

def ffmpeg_path() -> Path:
    return data_dir() / "ffmpeg" / ("ffmpeg.exe" if IS_WINDOWS else "ffmpeg")


def find_ffmpeg() -> str | None:
    p = ffmpeg_path()
    if p.exists():
        return str(p)
    return shutil.which("ffmpeg")


def ensure_ffmpeg(progress=None) -> str:
    """Путь к ffmpeg; если нет — качает сборку (≈100–150 МБ, один раз) и достаёт из неё ffmpeg.exe."""
    have = find_ffmpeg()
    if have:
        return have
    if not IS_WINDOWS:
        raise RuntimeError("поставь ffmpeg (sudo apt install ffmpeg)")
    from .downloads import download
    dest = ffmpeg_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err = None
    for url in FFMPEG_URLS:
        z = dest.parent / "ffmpeg.zip"
        try:
            download(url, z, progress=progress)
            with zipfile.ZipFile(z) as zf:
                member = next(n for n in zf.namelist() if n.lower().endswith("bin/ffmpeg.exe"))
                with zf.open(member) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            z.unlink(missing_ok=True)
            return str(dest)
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.get().warning("ffmpeg %s: %s", url, e)
            z.unlink(missing_ok=True)
    raise RuntimeError(f"не скачался ffmpeg: {last_err}")


def _popen(args, **kw):
    return subprocess.Popen(args, creationflags=NO_WINDOW if IS_WINDOWS else 0, **kw)


# ─────────────────────────── запись ───────────────────────────

def clips_dir() -> Path:
    if IS_WINDOWS:
        vids = Path(os.environ.get("USERPROFILE") or Path.home()) / "Videos"
        if vids.is_dir():
            p = vids / "Jarvis Clips"
            p.mkdir(parents=True, exist_ok=True)
            return p
    return sub("clips")


class ClipRecorder:
    """Фоновая запись. start()/stop() — включить/выключить, save() — сохранить клип (из любого потока)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.status = "выключено"
        self.encoder = ""
        self._proc = None
        self._stop = threading.Event()
        self._thread = None
        self._audio = None
        self._audio_thread = None
        self._lock = threading.Lock()
        self.ring_dir = Path(tempfile.gettempdir()) / "jarvis-clips-ring"
        self.last_clip: Path | None = None

    @property
    def seconds(self) -> int:
        s = int(self.cfg.get("clips_seconds") or 30)
        return s if s in (15, 30, 60, 120) else 30

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="clips", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        p = self._proc
        if p and p.poll() is None:
            try:
                p.stdin and p.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            p.terminate()
            try:
                p.wait(5)
            except Exception:  # noqa: BLE001
                p.kill()
        self._proc = None
        self.status = "выключено"

    def restart(self):
        self.stop()
        if self._thread:
            self._thread.join(6)
        self.start()

    def _run(self):
        if not IS_WINDOWS:
            self.status = "клипы работают только на Windows"
            return
        try:
            ff = ensure_ffmpeg(lambda d, t: setattr(self, "status", f"скачиваю ffmpeg (один раз): {d * 100 // max(t, 1)}%"))
        except Exception as e:  # noqa: BLE001
            self.status = f"ошибка: {e}"
            return
        if self.cfg.get("clips_audio", True) and not self._audio_thread:
            self._audio = AudioRing(self.seconds + 15)
            self._audio_thread = threading.Thread(target=self._audio_loop, name="clips-audio", daemon=True)
            self._audio_thread.start()
        fps = 60 if int(self.cfg.get("clips_fps") or 60) >= 60 else 30
        while not self._stop.is_set():
            ok = False
            for name, enc_fps, args in encoders(fps):
                if self._stop.is_set():
                    return
                shutil.rmtree(self.ring_dir, ignore_errors=True)
                self.ring_dir.mkdir(parents=True, exist_ok=True)
                cmd = record_args(ff, self.ring_dir, self.seconds, min(fps, enc_fps), args, int(self.cfg.get("clips_monitor") or 0))
                self.status = f"запускаю запись ({name})…"
                try:
                    self._proc = _popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                except Exception as e:  # noqa: BLE001
                    self.status = f"ошибка: {e}"
                    return
                # Первый кусок появляется через пару секунд; не завёлся кодек — ffmpeg сразу выходит.
                for _ in range(16):
                    if self._proc.poll() is not None or any(self.ring_dir.glob("seg_*.ts")):
                        break
                    time.sleep(0.5)
                if self._proc.poll() is None and any(self.ring_dir.glob("seg_*.ts")):
                    self.encoder = name
                    self.status = f"пишу экран: {name}, {min(fps, enc_fps)} к/с, последние {self.seconds} с"
                    log.get().info("клипы: %s", self.status)
                    ok = True
                    break
                proc = self._proc
                self.stop_proc()
                try:
                    err = (proc.communicate(timeout=5)[1] or b"").decode("utf-8", "replace").strip().splitlines()
                except Exception:  # noqa: BLE001
                    err = []
                log.get().warning("клипы: %s не завёлся: %s", name, err[-1] if err else "?")
            if not ok:
                self.status = "ошибка: не получилось записывать экран (нужна Windows 10 и видеокарта или ffmpeg)"
                return
            # Ждём, пока работает; если ffmpeg упал (смена разрешения, игра на весь экран) — перезапуск.
            while not self._stop.is_set() and self._proc and self._proc.poll() is None:
                self._stop.wait(2)
            if not self._stop.is_set():
                log.get().warning("клипы: запись остановилась, перезапускаю")
                self._stop.wait(3)

    def stop_proc(self):
        p = self._proc
        self._proc = None
        if p and p.poll() is None:
            p.kill()

    def _audio_loop(self):
        try:
            import soundcard as sc
        except Exception as e:  # noqa: BLE001
            log.get().warning("клипы: без звука (%s)", e)
            return
        while not self._stop.is_set():
            try:
                spk = sc.default_speaker()
                mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
                with mic.recorder(samplerate=AUDIO_RATE, channels=2, blocksize=1024) as rec:
                    name = spk.name
                    while not self._stop.is_set():
                        self._audio.add(rec.record(numframes=AUDIO_RATE // 10))
                        if sc.default_speaker().name != name:  # сменили колонки на наушники
                            break
            except Exception as e:  # noqa: BLE001
                log.get().warning("клипы: звук: %s", e)
                self._stop.wait(3)
        self._audio_thread = None

    def save(self, label: str = "") -> Path:
        """Склеить последние куски (+ звук) в mp4. Возвращает путь к клипу."""
        if not self.running:
            raise RuntimeError("запись клипов не идёт — включи её в настройках Джарвиса")
        ff = find_ffmpeg()
        now = time.time()
        files = [(p, p.stat().st_mtime) for p in self.ring_dir.glob("seg_*.ts") if p.stat().st_size > 0]
        chosen = pick_segments(files, now, self.seconds)
        if not chosen:
            raise RuntimeError("ещё нечего сохранять — подожди пару секунд")
        dur = clip_duration(chosen, now)
        out = clips_dir() / clip_name(datetime.now(), label)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Копируем куски, пока ffmpeg их не перезаписал.
            copies = []
            for i, (p, _) in enumerate(chosen):
                c = tmp / f"{i:03d}.ts"
                shutil.copyfile(p, c)
                copies.append(c)
            (tmp / "list.txt").write_text(concat_list(copies), encoding="utf-8")
            cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt")]
            audio = self._audio.last(dur) if self._audio is not None else None
            if audio is not None and len(audio) > AUDIO_RATE // 2:
                write_wav(tmp / "a.wav", audio)
                cmd += ["-i", str(tmp / "a.wav"), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-shortest"]
            cmd += ["-c:v", "copy", "-movflags", "+faststart", str(out)]
            r = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=NO_WINDOW if IS_WINDOWS else 0)
            if r.returncode != 0 or not out.exists():
                raise RuntimeError("ffmpeg: " + (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1])
        self.last_clip = out
        log.get().info("клип %s (%.0f с, %d МБ)", out.name, dur, out.stat().st_size >> 20)
        return out


def send_clip(path: Path, chat_id: str = "") -> str:
    """Отправить клип в Winter Chat. chat_id пусто — в личную группу «Джарвис». Возвращает, куда ушло."""
    import requests

    from .remote import MARK, ensure_chat
    from .winterchat import read_login
    login = read_login()
    if not login:
        raise RuntimeError("Winter Chat на этом ПК не найден или не выполнен вход")
    server, token, me, _ = login
    where = "в Winter Chat"
    if not chat_id:
        chat_id = ensure_chat(server, token, me)
        where = "в группу «Джарвис»"
    # 🤖 в начале — сообщение от Джарвиса: удалёнка не примет его за команду, даже если это группа «Джарвис».
    text = f"{MARK} 🎬 {path.stem}"
    with open(path, "rb") as f:
        r = requests.post(f"{server}/api/collections/messages/records", headers={"Authorization": token}, timeout=600,
                          data={"chat": chat_id, "text": text}, files={"files": (path.name, f, "video/mp4")})
    if r.status_code in (401, 403):
        raise RuntimeError("Winter Chat не пустил: войди в приложение заново")
    r.raise_for_status()
    return where
