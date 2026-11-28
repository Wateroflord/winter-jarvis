"""Скачивание моделей (Hugging Face, PyPI) с прогрессом и докачкой после обрыва."""
import os
import time
from pathlib import Path

import requests

from . import log

UA = {"User-Agent": "winter-jarvis/1.0"}


class Cancelled(Exception):
    pass


def download(url: str, dest: Path, progress=None, cancel=None, expected_size: int | None = None):
    """Качает url в dest. progress(done_bytes, total_bytes). Повторяет при обрыве, докачивает .part."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
        return dest
    part = dest.with_name(dest.name + ".part")
    tries = 25
    for attempt in range(tries):
        have = part.stat().st_size if part.exists() else 0
        headers = dict(UA)
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with requests.get(url, headers=headers, stream=True, timeout=30, allow_redirects=True) as r:
                if r.status_code == 416:  # уже всё скачано
                    break
                r.raise_for_status()
                if have and r.status_code != 206:
                    have = 0
                total = int(r.headers.get("Content-Length") or 0) + have
                mode = "ab" if have else "wb"
                done = have
                last = 0.0
                with open(part, mode) as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        if cancel and cancel():
                            raise Cancelled()
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        if progress and now - last > 0.2:
                            last = now
                            progress(done, total)
                if progress:
                    progress(done, total)
            break
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            log.get().warning("download %s (try %d): %s", url, attempt + 1, e)
            if attempt == tries - 1:
                raise
            time.sleep(min(15, 2 + attempt * 2))
    os.replace(part, dest)
    return dest


def hf_files(repo: str):
    """Файлы репозитория Hugging Face: [(имя, размер)]."""
    r = requests.get(f"https://huggingface.co/api/models/{repo}", params={"blobs": "true"}, headers=UA, timeout=30)
    r.raise_for_status()
    out = []
    for s in r.json().get("siblings", []):
        name = s.get("rfilename", "")
        if name and not name.startswith(".") and not name.lower().endswith((".md", ".gitattributes")):
            out.append((name, s.get("size")))
    return out


def hf_url(repo: str, path: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/main/{path}"


def hf_snapshot(repo: str, dest: Path, progress=None, cancel=None, only=None):
    """Скачивает весь репозиторий модели в dest (готовые файлы пропускает)."""
    files = hf_files(repo)
    if only:
        files = [f for f in files if f[0] in only]
    total = sum(s or 0 for _, s in files) or 1
    base = 0
    for name, size in files:
        target = Path(dest) / name

        def prog(d, t, _b=base):
            if progress:
                progress(_b + d, total)

        download(hf_url(repo, name), target, prog, cancel, size)
        base += size or (target.stat().st_size if target.exists() else 0)
    if progress:
        progress(total, total)
    (Path(dest) / ".complete").write_text("ok", encoding="utf-8")
    return Path(dest)


def _ver(v: str):
    parts = []
    for x in v.split("."):
        if not x.isdigit():
            return None  # пропускаем предварительные версии (rc, dev, post…)
        parts.append(int(x))
    return tuple(parts)


def pypi_wheel_url(package: str, platform_tag: str = "win_amd64", min_version=None, below=None):
    """Самая свежая версия пакета с PyPI, у которой есть сборка под Windows x64.

    min_version / below — кортежи, например (12, 8) и (13,). Возвращает (url, размер, имя файла).
    """
    r = requests.get(f"https://pypi.org/pypi/{package}/json", headers=UA, timeout=30)
    r.raise_for_status()
    rel = r.json().get("releases", {})
    for v in sorted((v for v in rel if _ver(v)), key=_ver, reverse=True):
        t = _ver(v)
        if (min_version and t < tuple(min_version)) or (below and t >= tuple(below)):
            continue
        for f in rel[v]:
            if f.get("packagetype") == "bdist_wheel" and platform_tag in f.get("filename", "") and not f.get("yanked"):
                return f["url"], f.get("size"), f["filename"]
    raise RuntimeError(f"нет сборки {package} для {platform_tag}")
