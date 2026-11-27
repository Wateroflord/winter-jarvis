"""Показатели системы для HUD: процессор, видеокарта, память, сеть, диск."""
import collections
import os
import socket
import threading
import time

import psutil

from . import log

try:
    import requests
except Exception:  # noqa: BLE001
    requests = None


class Gpu:
    def __init__(self):
        self.ok = False
        self.name = ""
        try:
            import pynvml
            self.nv = pynvml
            pynvml.nvmlInit()
            self.h = pynvml.nvmlDeviceGetHandleByIndex(0)
            n = pynvml.nvmlDeviceGetName(self.h)
            self.name = n.decode() if isinstance(n, bytes) else str(n)
            self.ok = True
        except Exception as e:  # noqa: BLE001
            log.get().info("NVML недоступен: %s", e)

    def read(self):
        if not self.ok:
            return {}
        nv = self.nv
        out = {"name": self.name.replace("NVIDIA GeForce ", "")}
        for k, fn in (("load", lambda: nv.nvmlDeviceGetUtilizationRates(self.h).gpu),
                      ("temp", lambda: nv.nvmlDeviceGetTemperature(self.h, nv.NVML_TEMPERATURE_GPU)),
                      ("mem", lambda: nv.nvmlDeviceGetMemoryInfo(self.h)),
                      ("power", lambda: nv.nvmlDeviceGetPowerUsage(self.h) / 1000.0),
                      ("fan", lambda: nv.nvmlDeviceGetFanSpeed(self.h))):
            try:
                v = fn()
                if k == "mem":
                    out["mem_used"] = v.used / 2**30
                    out["mem_total"] = v.total / 2**30
                else:
                    out[k] = v
            except Exception:  # noqa: BLE001
                pass
        return out


def _cpu_temp_lhm():
    """Температура процессора из LibreHardwareMonitor (если он запущен с веб-сервером на порту 8085)."""
    if requests is None:
        return None
    try:
        d = requests.get("http://127.0.0.1:8085/data.json", timeout=0.5).json()
    except Exception:  # noqa: BLE001
        return None
    found = []

    def walk(node):
        text = str(node.get("Text", ""))
        val = str(node.get("Value", ""))
        if "°C" in val and any(w in text for w in ("CPU Package", "Tctl", "Tdie", "Core (Tctl/Tdie)", "CPU Core")):
            try:
                found.append((0 if ("Package" in text or "Tctl" in text or "Tdie" in text) else 1,
                              float(val.replace(",", ".").split()[0])))
            except Exception:  # noqa: BLE001
                pass
        for ch in node.get("Children", []) or []:
            walk(ch)

    walk(d)
    return min(found)[1] if found else None


class Sensors(threading.Thread):
    """Раз в секунду собирает снимок показателей. self.snapshot — последний словарь."""

    def __init__(self):
        super().__init__(name="sensors", daemon=True)
        self.snapshot = {}
        self.hist = {k: collections.deque(maxlen=60) for k in ("cpu", "gpu", "down", "up")}
        self.gpu = Gpu()
        self.running = True
        self._ping_ms = None
        self._cpu_temp = None
        self.listeners = []

    def _ping_loop(self):
        while self.running:
            t = time.perf_counter()
            try:
                with socket.create_connection(("1.1.1.1", 443), timeout=2):
                    self._ping_ms = (time.perf_counter() - t) * 1000
            except OSError:
                self._ping_ms = None
            self._cpu_temp = _cpu_temp_lhm()
            time.sleep(5)

    def run(self):
        threading.Thread(target=self._ping_loop, name="ping", daemon=True).start()
        psutil.cpu_percent(None)
        last_net = psutil.net_io_counters()
        last_t = time.time()
        sysdrive = (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"
        disk_t = 0
        disk = {}
        while self.running:
            time.sleep(1)
            now = time.time()
            try:
                cpu = psutil.cpu_percent(None)
                vm = psutil.virtual_memory()
                net = psutil.net_io_counters()
                dt = max(0.1, now - last_t)
                down = (net.bytes_recv - last_net.bytes_recv) / dt
                up = (net.bytes_sent - last_net.bytes_sent) / dt
                last_net, last_t = net, now
                if now - disk_t > 30:
                    du = psutil.disk_usage(sysdrive)
                    disk = {"disk_free": du.free / 2**30, "disk_total": du.total / 2**30, "disk_name": sysdrive[:2]}
                    disk_t = now
                g = self.gpu.read()
                self.hist["cpu"].append(cpu)
                self.hist["gpu"].append(g.get("load", 0))
                self.hist["down"].append(down)
                self.hist["up"].append(up)
                freq = None
                try:
                    f = psutil.cpu_freq()
                    freq = f.current / 1000 if f else None
                except Exception:  # noqa: BLE001
                    pass
                self.snapshot = {
                    "cpu": cpu, "cpu_temp": self._cpu_temp, "cpu_freq": freq, "cpu_cores": psutil.cpu_count(),
                    "ram_used": (vm.total - vm.available) / 2**30, "ram_total": vm.total / 2**30, "ram_pct": vm.percent,
                    "down": down, "up": up, "ping": self._ping_ms, "gpu": g, **disk,
                }
                for fn in list(self.listeners):
                    fn(self.snapshot)
            except Exception as e:  # noqa: BLE001
                log.get().warning("sensors: %s", e)

    def describe(self) -> str:
        """Текст для голосового ответа «как там система»."""
        s = self.snapshot
        if not s:
            return "Данные ещё собираются."
        parts = [f"Процессор загружен на {s['cpu']:.0f} процентов"]
        if s.get("cpu_temp"):
            parts[-1] += f", температура {s['cpu_temp']:.0f} градусов"
        g = s.get("gpu") or {}
        if g:
            t = f"видеокарта на {g.get('load', 0):.0f} процентов"
            if g.get("temp") is not None:
                t += f", {g['temp']:.0f} градусов"
            if g.get("mem_total"):
                t += f", занято {g['mem_used']:.1f} из {g['mem_total']:.0f} гигабайт видеопамяти"
            parts.append(t)
        parts.append(f"оперативной памяти занято {s['ram_used']:.1f} из {s['ram_total']:.0f} гигабайт")
        if s.get("ping") is not None:
            parts.append(f"пинг {s['ping']:.0f} миллисекунд")
        return ", ".join(parts) + "."


def human_speed(bps: float) -> str:
    if bps >= 1e6:
        return f"{bps / 1e6:.1f} МБ/с"
    if bps >= 1e3:
        return f"{bps / 1e3:.0f} КБ/с"
    return f"{bps:.0f} Б/с"
