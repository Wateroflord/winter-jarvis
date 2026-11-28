"""Пакет для видеокарты NVIDIA (cuBLAS + cuDNN), чтобы распознавание речи работало на GPU.

Он большой (~1 ГБ), поэтому не входит в установщик: скачивается по кнопке в настройках.
Берём официальные сборки NVIDIA с PyPI (для RTX 50xx нужна CUDA 12.8+).
"""
import os
import zipfile
from pathlib import Path

from . import log
from .downloads import download, pypi_wheel_url
from .paths import IS_WINDOWS, gpu_dir

# (пакет, минимальная версия, «ниже чем»): RTX 50xx (Blackwell) нужна CUDA 12.8+, CTranslate2 собран под CUDA 12 и cuDNN 9
PACKAGES = [("nvidia-cublas-cu12", (12, 8), (13,)), ("nvidia-cudnn-cu12", (9,), (10,)),
            ("nvidia-cuda-runtime-cu12", (12, 8), (13,))]
_added = False


def installed() -> bool:
    d = gpu_dir()
    return (d / ".complete").exists() and any(d.glob("cublas64_*.dll")) and any(d.glob("cudnn*.dll"))


def activate():
    """Делает DLL видны для CTranslate2 (вызывать до загрузки модели)."""
    global _added
    if _added or not IS_WINDOWS or not installed():
        return
    d = str(gpu_dir())
    try:
        os.add_dll_directory(d)
    except Exception:  # noqa: BLE001
        pass
    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    _added = True


def has_nvidia() -> bool:
    try:
        import pynvml
        pynvml.nvmlInit()
        n = pynvml.nvmlDeviceGetCount()
        pynvml.nvmlShutdown()
        return n > 0
    except Exception:  # noqa: BLE001
        return False


def install(progress=None, cancel=None):
    """progress(текст, доля 0..1)."""
    d = gpu_dir()
    tmp = d / "_wheels"
    tmp.mkdir(exist_ok=True)
    plan = []
    if progress:
        progress("Ищу файлы NVIDIA…", -1)
    for pkg, lo, hi in PACKAGES:
        url, size, fname = pypi_wheel_url(pkg, min_version=lo, below=hi)
        plan.append((pkg, url, size or 0, fname))
    total = sum(p[2] for p in plan) or 1
    base = 0
    for pkg, url, size, fname in plan:
        whl = tmp / fname

        def prog(done, _t, _b=base, _p=pkg):
            if progress:
                progress(f"Скачиваю {_p}", min(0.99, (_b + done) / total))

        download(url, whl, prog, cancel, size or None)
        if progress:
            progress(f"Распаковываю {pkg}", min(0.99, (base + size) / total))
        with zipfile.ZipFile(whl) as z:
            for m in z.namelist():
                if m.lower().endswith(".dll"):
                    target = d / Path(m).name
                    with z.open(m) as src, open(target, "wb") as dst:
                        while True:
                            b = src.read(1 << 20)
                            if not b:
                                break
                            dst.write(b)
        try:
            whl.unlink()
        except OSError:
            pass
        base += size
    (d / ".complete").write_text("ok", encoding="utf-8")
    log.get().info("gpu pack installed: %s", [p[3] for p in plan])
    if progress:
        progress("Готово", 1.0)


def remove():
    d = gpu_dir()
    for f in d.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass
