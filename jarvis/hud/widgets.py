"""Все виджеты HUD."""
import math
import time
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainterPath, QPen, QRadialGradient

from ..llm import MONTHS, WEEKDAYS
from ..sensors import human_speed
from . import style as S
from .base import HudWindow

STATE_COLOR = {"idle": S.CYAN, "hotkey": S.CYAN, "listening": S.ICE, "thinking": S.ORANGE, "speaking": S.ICE,
               "loading": S.CYAN, "error": S.RED, "paused": S.GRAY}


class CoreWidget(HudWindow):
    """Дуговой реактор: показывает, что делает Джарвис, и громкость микрофона."""
    wid, title = "core", "Джарвис"
    base_w, base_h = 210, 232
    default_pos = (0.884, 0.022)
    animated = True

    def __init__(self, hub):
        super().__init__(hub)
        self._lvl = 0.0

    def paint(self, p, r):
        a = self.alpha
        hub = self.hub
        st = hub.state
        t = hub.t
        accent = STATE_COLOR.get(st, S.CYAN)
        c = QPointF(r.center().x(), 98)
        lvl = hub.mic_level()
        self._lvl += (lvl - self._lvl) * 0.35
        speed = {"thinking": 3.0, "listening": 1.6, "speaking": 1.3, "loading": 2.2}.get(st, 0.6)
        # внешнее кольцо и деления
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(S.col(60 * a, accent), 1))
        p.drawEllipse(c, 92, 92)
        p.setPen(QPen(S.col(120 * a, accent), 1))
        for i in range(60):
            ang = math.radians(i * 6 + t * 8)
            r1, r2 = 86, (80 if i % 5 == 0 else 83)
            p.drawLine(QPointF(c.x() + r1 * math.cos(ang), c.y() + r1 * math.sin(ang)),
                       QPointF(c.x() + r2 * math.cos(ang), c.y() + r2 * math.sin(ang)))
        # вращающиеся сегменты
        rect = QRectF(c.x() - 72, c.y() - 72, 144, 144)
        base = (t * 40 * speed) % 360
        p.setPen(QPen(S.col(210 * a, accent), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        for i in range(10):
            p.drawArc(rect, int((base + i * 36) * 16), 22 * 16)
        rect2 = QRectF(c.x() - 58, c.y() - 58, 116, 116)
        p.setPen(QPen(S.col(150 * a, accent), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        for i in range(3):
            p.drawArc(rect2, int((-base * 1.6 + i * 120) * 16), 80 * 16)
        # кольцо громкости микрофона
        if st in ("listening", "idle", "hotkey", "thinking") and hub.mic_level() > 0:
            rr = 64 + self._lvl * 10
            p.setPen(QPen(S.col((60 + 180 * self._lvl) * a, S.ICE), 1.5 + self._lvl * 4))
            p.drawEllipse(c, rr, rr)
        # загрузка
        if st == "loading" and hub.load_frac > 0:
            p.setPen(QPen(S.col(240 * a, S.ICE), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(c.x() - 92, c.y() - 92, 184, 184), 90 * 16, int(-360 * 16 * hub.load_frac))
        # центр
        pulse = 0.5 + 0.5 * math.sin(t * (6 if st in ("listening", "speaking") else 2.2))
        core_r = 34 + (4 * pulse if st in ("listening", "speaking") else 1.5 * pulse)
        g = QRadialGradient(c, core_r * 1.6)
        g.setColorAt(0.0, S.col(255 * a, S.ICE))
        g.setColorAt(0.35, S.col(200 * a, accent))
        g.setColorAt(0.75, S.col(60 * a, accent))
        g.setColorAt(1.0, S.col(0, accent))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, core_r * 1.6, core_r * 1.6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(S.col(230 * a, S.ICE), 1.6))
        p.drawEllipse(c, core_r * 0.62, core_r * 0.62)
        # треугольник в центре (как у реактора Mark VI)
        tri = QPainterPath()
        for i in range(3):
            ang = math.radians(-90 + i * 120)
            pt = QPointF(c.x() + core_r * 0.5 * math.cos(ang), c.y() + core_r * 0.5 * math.sin(ang))
            if i == 0:
                tri.moveTo(pt)
            else:
                tri.lineTo(pt)
        tri.closeSubpath()
        p.setPen(QPen(S.col(200 * a, S.BG), 1.4))
        p.drawPath(tri)
        # подписи
        S.glow_text(p, QRectF(0, 194, r.width(), 18), Qt.AlignmentFlag.AlignCenter, "Д Ж А Р В И С",
                    S.font(14, bold=True, spacing=130), alpha=a)
        sub = hub.state_text
        if st == "loading" and hub.load_what:
            sub = f"{hub.load_what} {int(hub.load_frac * 100)}%"
        S.text(p, QRectF(4, 212, r.width() - 8, 16), sub, px=11, color=accent, alpha=220 * a,
               flags=Qt.AlignmentFlag.AlignCenter)


class DialogWidget(HudWindow):
    """Субтитры: что ты сказал и что ответил Джарвис."""
    wid, title = "dialog", "Диалог"
    base_w, base_h = 540, 92
    default_pos = (0.359, 0.815)
    auto_hide = True
    animated = True
    SHOW_FOR = 12.0

    def _fade(self):
        age = time.time() - self.hub.dialog_at
        if age > self.SHOW_FOR:
            return 0.0
        return 1.0 if age < self.SHOW_FOR - 2 else (self.SHOW_FOR - age) / 2

    def has_content(self):
        return self._fade() > 0

    def paint(self, p, r):
        f = self._fade() if not self.edit else 1.0
        a = self.alpha * f
        heard = self.hub.dialog_heard or ("…" if not self.edit else "Джарвис, сколько времени?")
        reply = self.hub.dialog_reply or ("" if not self.edit else "Сейчас 21 час 45 минут, сэр.")
        hint = self.hub.dialog_raw and not reply and not self.edit
        S.panel(p, r, fill=95 * f, alpha=f)
        S.text(p, QRectF(16, 10, 50, 20), "ВЫ ›", px=11, bold=True, color=S.CYAN, alpha=220 * a)
        S.text(p, QRectF(64, 10, r.width() - 80, 20), heard, px=13, color=S.CYAN, alpha=230 * a)
        if hint:
            S.text(p, QRectF(16, 38, r.width() - 32, 20), "Не команда — начни со слова «Джарвис» или нажми горячую клавишу",
                   px=12, color=S.CYAN, alpha=150 * a)
            return
        S.text(p, QRectF(16, 36, 90, 20), "ДЖАРВИС ›", px=11, bold=True, color=S.ICE, alpha=240 * a)
        p.setFont(S.font(14))
        p.setPen(S.col(250 * a, S.ICE))
        p.drawText(QRectF(100, 34, r.width() - 116, 50),
                   S.fl(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | S.fl(Qt.TextFlag.TextWordWrap), reply)


class ClockWidget(HudWindow):
    wid, title = "clock", "Время"
    base_w, base_h = 290, 112
    default_pos = (0.012, 0.022)
    animated = True

    def paint(self, p, r):
        a = self.alpha
        now = datetime.now()
        S.panel(p, r, alpha=a)
        big = S.font(54, bold=True)
        hhmm = now.strftime("%H:%M")
        S.glow_text(p, QRectF(16, 14, 190, 60), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, hhmm, big, alpha=a)
        sx = 16 + QFontMetricsF(big).horizontalAdvance(hhmm) + 4
        S.text(p, QRectF(sx, 40, 60, 30), now.strftime(":%S"), px=22, color=S.CYAN, alpha=220 * a)
        date = f"{WEEKDAYS[now.weekday()]} · {now.day} {MONTHS[now.month - 1]} {now.year}".upper()
        S.text(p, QRectF(18, 76, r.width() - 36, 16), date, px=11, color=S.CYAN, alpha=220 * a)
        # секундная полоса
        frac = (now.second + now.microsecond / 1e6) / 60
        p.fillRect(QRectF(18, 96, (r.width() - 36), 2), S.col(40 * a))
        p.fillRect(QRectF(18, 96, (r.width() - 36) * frac, 2), S.col(230 * a, S.ICE))
        # маленький вращающийся индикатор справа
        c = QPointF(r.width() - 38, 42)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(S.col(120 * a), 1))
        p.drawEllipse(c, 18, 18)
        p.setPen(QPen(S.col(230 * a), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(QRectF(c.x() - 14, c.y() - 14, 28, 28), int(90 * 16 - frac * 360 * 16), 40 * 16)
        p.setPen(QPen(S.col(160 * a, S.ICE), 1.4))
        m = math.radians(90 - (now.minute / 60) * 360)
        p.drawLine(c, QPointF(c.x() + 10 * math.cos(m), c.y() - 10 * math.sin(m)))


def _fmt_temp(v):
    return f"{v:.0f}°C" if v is not None else "—"


class CpuWidget(HudWindow):
    wid, title = "cpu", "Процессор"
    base_w, base_h = 232, 122
    default_pos = (0.876, 0.272)

    def paint(self, p, r):
        a = self.alpha
        s = self.hub.sensors.snapshot if self.hub.sensors else {}
        load = s.get("cpu", 0) or 0
        color = S.level_color(load / 100)
        S.panel(p, r, alpha=a)
        S.header(p, r, self.title, f"{s.get('cpu_cores') or ''} потоков" if s.get("cpu_cores") else "", alpha=a)
        S.arc_gauge(p, QPointF(56, 74), 30, load / 100, 5, color, f"{load:.0f}", "%", alpha=a)
        temp = s.get("cpu_temp")
        S.text(p, QRectF(104, 34, 110, 22), _fmt_temp(temp), px=20, bold=True,
               color=S.level_color((temp or 0) / 95), alpha=240 * a)
        f = s.get("cpu_freq")
        S.text(p, QRectF(104, 56, 110, 14), f"{f:.2f} ГГц" if f else "частота —", px=10, color=S.CYAN, alpha=190 * a)
        hist = self.hub.sensors.hist["cpu"] if self.hub.sensors else []
        S.sparkline(p, QRectF(104, 76, 112, 30), hist, 100, color, alpha=a)


class GpuWidget(HudWindow):
    wid, title = "gpu", "Видеокарта"
    base_w, base_h = 232, 150
    default_pos = (0.876, 0.400)

    def paint(self, p, r):
        a = self.alpha
        g = (self.hub.sensors.snapshot.get("gpu") if self.hub.sensors else None) or {}
        S.panel(p, r, alpha=a)
        S.header(p, r, self.title, g.get("name", "")[:18], alpha=a)
        if not g:
            S.text(p, QRectF(16, 40, r.width() - 32, 40), "нет данных (нужна NVIDIA)", px=12, color=S.CYAN, alpha=180 * a)
            return
        load = g.get("load", 0) or 0
        color = S.level_color(load / 100)
        S.arc_gauge(p, QPointF(56, 74), 30, load / 100, 5, color, f"{load:.0f}", "%", alpha=a)
        temp = g.get("temp")
        S.text(p, QRectF(104, 34, 110, 22), _fmt_temp(temp), px=20, bold=True, color=S.level_color((temp or 0) / 90), alpha=240 * a)
        extra = []
        if g.get("power") is not None:
            extra.append(f"{g['power']:.0f} Вт")
        if g.get("fan") is not None:
            extra.append(f"вент. {g['fan']}%")
        S.text(p, QRectF(104, 56, 116, 14), " · ".join(extra) or "—", px=10, color=S.CYAN, alpha=190 * a)
        hist = self.hub.sensors.hist["gpu"]
        S.sparkline(p, QRectF(104, 74, 112, 26), hist, 100, color, alpha=a)
        if g.get("mem_total"):
            frac = g["mem_used"] / g["mem_total"]
            S.text(p, QRectF(16, 110, 120, 14), "ВИДЕОПАМЯТЬ", px=10, bold=True, color=S.CYAN, alpha=210 * a)
            S.text(p, QRectF(100, 110, 116, 14), f"{g['mem_used']:.1f} / {g['mem_total']:.0f} ГБ", px=10, color=S.ICE,
                   alpha=230 * a, flags=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            S.bar(p, QRectF(16, 127, r.width() - 32, 7), frac, S.level_color(frac), alpha=a)


class RamWidget(HudWindow):
    wid, title = "ram", "Память"
    base_w, base_h = 232, 76
    default_pos = (0.876, 0.555)

    def paint(self, p, r):
        a = self.alpha
        s = self.hub.sensors.snapshot if self.hub.sensors else {}
        S.panel(p, r, alpha=a)
        pct = s.get("ram_pct", 0) or 0
        S.header(p, r, self.title, f"{pct:.0f}%", alpha=a)
        if s:
            S.text(p, QRectF(16, 30, r.width() - 32, 18), f"{s['ram_used']:.1f} из {s['ram_total']:.0f} ГБ", px=14, bold=True,
                   color=S.ICE, alpha=235 * a)
        S.bar(p, QRectF(16, 52, r.width() - 32, 8), pct / 100, S.level_color(pct / 100), alpha=a)


class NetWidget(HudWindow):
    wid, title = "net", "Сеть"
    base_w, base_h = 232, 106
    default_pos = (0.876, 0.640)

    def paint(self, p, r):
        a = self.alpha
        s = self.hub.sensors.snapshot if self.hub.sensors else {}
        S.panel(p, r, alpha=a)
        ping = s.get("ping")
        S.header(p, r, self.title, f"пинг {ping:.0f} мс" if ping is not None else "нет связи", alpha=a,
                 accent=S.CYAN if ping is not None else S.RED)
        S.arrow(p, 16, 35, False, S.ICE, a)
        S.text(p, QRectF(28, 30, 90, 18), human_speed(s.get("down", 0) or 0), px=13, bold=True, color=S.ICE, alpha=235 * a)
        S.arrow(p, 120, 35, True, S.CYAN, a)
        S.text(p, QRectF(132, 30, 86, 18), human_speed(s.get("up", 0) or 0), px=13, bold=True, color=S.CYAN, alpha=220 * a)
        if self.hub.sensors:
            hist = list(self.hub.sensors.hist["down"])
            S.sparkline(p, QRectF(16, 56, r.width() - 32, 34), hist, max(hist + [50_000]), S.CYAN, alpha=a)


class DiskWidget(HudWindow):
    wid, title = "disk", "Диск"
    base_w, base_h = 232, 76
    default_pos = (0.876, 0.752)
    default_on = False

    def paint(self, p, r):
        a = self.alpha
        s = self.hub.sensors.snapshot if self.hub.sensors else {}
        S.panel(p, r, alpha=a)
        S.header(p, r, f"{self.title} {s.get('disk_name', '')}", alpha=a)
        if s.get("disk_total"):
            free, tot = s["disk_free"], s["disk_total"]
            S.text(p, QRectF(16, 30, r.width() - 32, 18), f"свободно {free:.0f} из {tot:.0f} ГБ", px=13, bold=True,
                   color=S.ICE, alpha=235 * a)
            used = 1 - free / tot
            S.bar(p, QRectF(16, 52, r.width() - 32, 8), used, S.level_color(used), alpha=a)


def _mmss(sec):
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class MusicWidget(HudWindow):
    wid, title = "music", "Музыка"
    base_w, base_h = 330, 98
    default_pos = (0.012, 0.862)

    def paint(self, p, r):
        a = self.alpha
        i = self.hub.media.info if self.hub.media else {}
        S.panel(p, r, alpha=a)
        S.header(p, r, self.title, i.get("app", "") if i else "", alpha=a)
        if not i or not i.get("title"):
            S.text(p, QRectF(16, 34, r.width() - 32, 20), "Ничего не играет" if (self.hub.media and self.hub.media.ok) else
                   "нет данных о плеере", px=13, color=S.CYAN, alpha=170 * a)
            return
        # значок play/pause
        c = QPointF(30, 52)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(S.col(200 * a), 1.4))
        p.drawEllipse(c, 13, 13)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(S.col(240 * a, S.ICE))
        if i.get("playing"):
            p.drawRect(QRectF(c.x() - 5, c.y() - 6, 3.5, 12))
            p.drawRect(QRectF(c.x() + 1.5, c.y() - 6, 3.5, 12))
        else:
            tri = QPainterPath()
            tri.moveTo(c.x() - 4, c.y() - 7)
            tri.lineTo(c.x() + 7, c.y())
            tri.lineTo(c.x() - 4, c.y() + 7)
            tri.closeSubpath()
            p.drawPath(tri)
        S.text(p, QRectF(52, 32, r.width() - 68, 20), i["title"], px=15, bold=True, color=S.ICE, alpha=245 * a)
        S.text(p, QRectF(52, 52, r.width() - 68, 16), i.get("artist", ""), px=12, color=S.CYAN, alpha=210 * a)
        end = i.get("end") or 0
        if end > 0:
            pos = i.get("pos", 0)
            S.bar(p, QRectF(52, 76, r.width() - 140, 4), pos / end, S.CYAN, alpha=a, segments=0)
            S.text(p, QRectF(r.width() - 84, 70, 70, 14), f"{_mmss(pos)} / {_mmss(end)}", px=10, color=S.ICE,
                   alpha=200 * a, flags=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class ChatWidget(HudWindow):
    wid, title = "chat", "Winter Chat"
    base_w, base_h = 330, 150
    default_pos = (0.012, 0.400)

    def paint(self, p, r):
        a = self.alpha
        ch = self.hub.chat
        S.panel(p, r, alpha=a)
        new = ch.new_count if ch else 0
        S.header(p, r, self.title, f"новых: {new}" if new else "", alpha=a, accent=S.ORANGE if new else S.CYAN)
        if not ch or ch.status != "ok":
            msg = {"нет входа": "Войди в Winter Chat на этом ПК", "войди в Winter Chat": "Войди в Winter Chat заново",
                   "сервер недоступен": "Сервер чата недоступен"}.get(ch.status if ch else "", "Нет данных")
            S.text(p, QRectF(16, 36, r.width() - 32, 20), msg, px=12, color=S.CYAN, alpha=170 * a)
            return
        if not ch.messages:
            S.text(p, QRectF(16, 36, r.width() - 32, 20), "Сообщений за 2 дня нет", px=12, color=S.CYAN, alpha=170 * a)
            return
        y = 32
        for m in ch.messages[:3]:
            fresh = m["created"] > ch._spoken_until
            who = m["who"] + (f" · {m['group']}" if m["group"] else "")
            S.text(p, QRectF(16, y, r.width() - 32, 14), who, px=11, bold=True, color=S.ORANGE if fresh else S.CYAN, alpha=230 * a)
            S.text(p, QRectF(16, y + 14, r.width() - 32, 16), m["text"], px=12, color=S.ICE, alpha=235 * a)
            y += 36


class TimersWidget(HudWindow):
    wid, title = "timers", "Таймеры"
    base_w, base_h = 290, 100
    default_pos = (0.012, 0.150)
    auto_hide = True

    def has_content(self):
        return bool(self.hub.timers())

    def paint(self, p, r):
        a = self.alpha
        ts = sorted(self.hub.timers(), key=lambda t: t["end"])[:3]
        S.panel(p, r, alpha=a)
        S.header(p, r, self.title, f"{len(ts)}" if ts else "", alpha=a)
        if not ts:
            S.text(p, QRectF(16, 34, r.width() - 32, 20), "«Джарвис, таймер на 5 минут»", px=12, color=S.CYAN, alpha=160 * a)
            return
        y = 30
        now = time.time()
        for t in ts:
            left = t["end"] - now
            S.text(p, QRectF(16, y, 170, 16), t["label"] or "Таймер", px=12, color=S.ICE, alpha=230 * a)
            S.text(p, QRectF(r.width() - 96, y, 80, 16), _mmss(left), px=14, bold=True, mono=True,
                   color=S.ORANGE if left < 30 else S.ICE, alpha=245 * a,
                   flags=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            S.bar(p, QRectF(16, y + 18, r.width() - 32, 3), 1 - left / max(1, t["total"]), S.CYAN, alpha=a, segments=0)
            y += 22


ALL = [CoreWidget, DialogWidget, ClockWidget, CpuWidget, GpuWidget, RamWidget, NetWidget, DiskWidget, MusicWidget,
       ChatWidget, TimersWidget]
