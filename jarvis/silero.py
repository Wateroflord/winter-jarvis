"""Голос Silero — живее, чем Piper. Бесплатно и локально (лицензия моделей Silero: только некоммерческое
использование — для себя можно).

Ставится отдельным пакетом по кнопке (~250 МБ скачать): маленькая официальная Python с python.org, PyTorch
(CPU) с PyPI и модель v4_ru с models.silero.ai. Работает в отдельном процессе, Джарвис говорит с ним через stdin.
"""
import base64
import json
import os
import shutil
import subprocess
import threading
import zipfile

import numpy as np

from . import log
from .downloads import download, pypi_wheel_url
from .paths import IS_WINDOWS, resource, sub

PY_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
MODEL_URL = "https://models.silero.ai/models/tts/ru/v4_ru.pt"
SPEAKERS = {"aidar": "Айдар (мужской)", "eugene": "Евгений (мужской)", "baya": "Бая (женский)",
            "kseniya": "Ксения (женский)", "xenia": "Ксения 2 (женский)"}
# (пакет, тег сборки, мин. версия, «ниже чем»). torch.package (формат моделей Silero) надёжно работает в 2.5.
WHEELS = [("torch", "cp312-cp312-win_amd64", (2, 5), (2, 6)), ("numpy", "cp312-cp312-win_amd64", (2,), (3,)),
          ("typing-extensions", "py3-none-any", None, None), ("sympy", "py3-none-any", (1, 13), (1, 14)),
          ("mpmath", "py3-none-any", (1, 3), (1, 4)), ("filelock", "py3-none-any", None, None),
          ("networkx", "py3-none-any", None, None), ("jinja2", "py3-none-any", None, None),
          ("markupsafe", "cp312-cp312-win_amd64", None, None), ("fsspec", "py3-none-any", None, None),
          ("setuptools", "py3-none-any", None, None)]


def pack_dir():
    return sub("silero")


def installed() -> bool:
    d = pack_dir()
    return (d / ".complete").exists() and (d / "python" / "python.exe").exists() and (d / "v4_ru.pt").exists()


def install(progress=None, cancel=None):
    """progress(текст, доля 0..1 или -1)."""
    d = pack_dir()
    (d / ".complete").unlink(missing_ok=True)
    py, lib, tmp = d / "python", d / "lib", d / "_dl"
    tmp.mkdir(exist_ok=True)
    say = progress or (lambda *_: None)
    plan = [("python", PY_URL, tmp / "python.zip"), ("модель", MODEL_URL, d / "v4_ru.pt")]
    say("Ищу файлы…", -1)
    for name, tag, lo, hi in WHEELS:
        url, _size, fname = pypi_wheel_url(name, platform_tag=tag, min_version=lo, below=hi)
        plan.append((name, url, tmp / fname))
    for i, (name, url, dest) in enumerate(plan):
        if not dest.exists():
            download(url, dest, (lambda done, total, i=i, name=name:
                                 say(f"Скачиваю {name}…", (i + (done / total if total else 0)) / len(plan))), cancel)
    say("Распаковываю…", -1)
    shutil.rmtree(py, ignore_errors=True)
    shutil.rmtree(lib, ignore_errors=True)
    with zipfile.ZipFile(tmp / "python.zip") as z:
        z.extractall(py)
    lib.mkdir(parents=True, exist_ok=True)
    for f in tmp.glob("*.whl"):
        with zipfile.ZipFile(f) as z:
            z.extractall(lib)
    shutil.rmtree(tmp, ignore_errors=True)
    (d / ".complete").write_text("ok", encoding="utf-8")
    say("Готово", 1.0)


_ONES = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_ONES_F = ["", "одна", "две"]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
          "семнадцать", "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_HUNDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]


def _triple(n, fem=False):
    h, t, o = n // 100, n // 10 % 10, n % 10
    w = [_HUNDS[h]]
    if t == 1:
        w.append(_TEENS[o])
    else:
        w.append(_TENS[t])
        w.append(_ONES_F[o] if fem and o in (1, 2) else _ONES[o])
    return " ".join(x for x in w if x)


def _form(n, one, few, many):
    n = abs(n) % 100
    if 11 <= n <= 19:
        return many
    return one if n % 10 == 1 else few if n % 10 in (2, 3, 4) else many


def num_words(n: int) -> str:
    """Число словами (Silero не читает цифры)."""
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + num_words(-n)
    parts = []
    for div, forms, fem in ((10**9, ("миллиард", "миллиарда", "миллиардов"), False),
                            (10**6, ("миллион", "миллиона", "миллионов"), False),
                            (1000, ("тысяча", "тысячи", "тысяч"), True)):
        if n >= div:
            k = n // div
            parts += [_triple(k, fem), _form(k, *forms)]
            n %= div
    if n:
        parts.append(_triple(n))
    return " ".join(p for p in parts if p)


def prepare(text: str) -> str:
    import re
    text = re.sub(r"(\d+)[.,](\d+)", lambda m: f"{num_words(int(m.group(1)))} и {num_words(int(m.group(2)))}", text)
    text = re.sub(r"\d+", lambda m: num_words(int(m.group(0))) if len(m.group(0)) < 12 else m.group(0), text)
    text = text.replace("%", " процентов").replace("°", " градусов").replace("+", " плюс ")
    return re.sub(r"\s+", " ", text).strip()


class SileroVoice:
    """Клиент к процессу silero_worker.py. synth(text) → (int16 numpy, 48000)."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.error = ""

    def start(self):
        if self.proc and self.proc.poll() is None:
            return True
        if not installed():
            self.error = "голос Silero не установлен"
            return False
        d = pack_dir()
        self.proc = subprocess.Popen([str(d / "python" / "python.exe"), str(resource("assets/silero_worker.py")),
                                      str(d / "lib"), str(d / "v4_ru.pt")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=0x08000000 if IS_WINDOWS else 0, text=True, encoding="utf-8")
        line = self.proc.stdout.readline()
        if not line or not json.loads(line).get("ready"):
            err = self.proc.stderr.read()[-400:] if self.proc.poll() is not None else ""
            self.error = f"Silero не запустился: {err or line}"
            log.get().warning(self.error)
            self.stop()
            return False
        log.get().info("голос Silero готов")
        return True

    def synth(self, text: str, speaker: str = "aidar"):
        with self.lock:
            if not self.start():
                return None, 0
            self.proc.stdin.write(json.dumps({"text": prepare(text), "speaker": speaker}) + "\n")
            self.proc.stdin.flush()
            resp = json.loads(self.proc.stdout.readline() or "{}")
        if "pcm" not in resp:
            self.error = resp.get("error", "нет ответа")
            log.get().info("silero: %s", self.error)
            return None, 0
        return np.frombuffer(base64.b64decode(resp["pcm"]), dtype=np.int16), int(resp.get("sr", 48000))

    def stop(self):
        if self.proc:
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass
        self.proc = None


def remove():
    shutil.rmtree(pack_dir(), ignore_errors=True)
    os.makedirs(pack_dir(), exist_ok=True)
