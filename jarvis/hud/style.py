"""Стиль HUD как у Тони Старка: голубое свечение, срезанные углы, дуги и тонкие линии."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen

from ..paths import resource

CYAN = QColor(86, 214, 255)
ICE = QColor(205, 244, 255)
ORANGE = QColor(255, 176, 64)
RED = QColor(255, 84, 84)
GREEN = QColor(110, 255, 190)
GRAY = QColor(130, 150, 165)
BG = QColor(3, 16, 26)

FAMILY = "Segoe UI"
MONO = "Consolas"


def load_fonts():
    """Шрифт Exo 2 (кириллица, «технический» вид), если он есть в сборке."""
    global FAMILY
    d = resource("assets/fonts")
    if not d.is_dir():
        return
    for f in sorted(d.glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(f))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if fams:
            FAMILY = fams[0]


def fl(flags):
    """Флаги выравнивания → int (в разных версиях PySide6 флаги разных типов нельзя складывать напрямую)."""
    if isinstance(flags, int):
        return flags
    v = getattr(flags, "value", flags)
    return int(v)


def col(alpha, base=CYAN):
    c = QColor(base)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def font(px, bold=False, mono=False, spacing=100):
    f = QFont(MONO if mono else FAMILY)
    f.setPixelSize(max(1, int(px)))
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    if spacing != 100:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, spacing)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def level_color(frac):
    if frac >= 0.9:
        return RED
    if frac >= 0.75:
        return ORANGE
    return CYAN


def cut_rect_path(r: QRectF, cut=10.0):
    p = QPainterPath()
    p.moveTo(r.left() + cut, r.top())
    p.lineTo(r.right(), r.top())
    p.lineTo(r.right(), r.bottom() - cut)
    p.lineTo(r.right() - cut, r.bottom())
    p.lineTo(r.left(), r.bottom())
    p.lineTo(r.left(), r.top() + cut)
    p.closeSubpath()
    return p


def panel(p: QPainter, r: QRectF, accent=CYAN, fill=125, cut=12.0, alpha=1.0):
    """Полупрозрачная панель со срезанными углами, свечением и уголками."""
    r = r.adjusted(2, 2, -2, -2)
    path = cut_rect_path(r, cut)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, col(fill * alpha, BG))
    g.setColorAt(1, col(fill * 0.72 * alpha, BG))
    p.fillPath(path, g)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(col(38 * alpha, accent), 4))
    p.drawPath(path)
    p.setPen(QPen(col(150 * alpha, accent), 1.0))
    p.drawPath(path)
    # яркие уголки
    p.setPen(QPen(col(235 * alpha, accent), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
    L = 14
    p.drawLine(QPointF(r.right() - L, r.top()), QPointF(r.right(), r.top()))
    p.drawLine(QPointF(r.right(), r.top()), QPointF(r.right(), r.top() + L))
    p.drawLine(QPointF(r.left(), r.bottom() - L), QPointF(r.left(), r.bottom()))
    p.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.left() + L, r.bottom()))
    p.drawLine(QPointF(r.left() + cut, r.top()), QPointF(r.left() + cut + L * 1.6, r.top()))


def header(p: QPainter, r: QRectF, text: str, right: str = "", accent=CYAN, alpha=1.0):
    """Заголовок панели: МАЛЕНЬКИЕ БУКВЫ + линия, справа — значок/доп. текст."""
    f = font(11, bold=True, spacing=118)
    p.setFont(f)
    fm = QFontMetricsF(f)
    x, y = r.left() + 16, r.top() + 9
    p.setPen(col(235 * alpha, accent))
    p.drawText(QRectF(x, y, r.width() - 32, 16), fl(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text.upper())
    tw = fm.horizontalAdvance(text.upper())
    rw = 0.0
    if right:
        fr = font(10, spacing=106)
        p.setFont(fr)
        rw = QFontMetricsF(fr).horizontalAdvance(right)
        p.setPen(col(190 * alpha, ICE))
        p.drawText(QRectF(r.right() - 16 - rw, y, rw + 2, 16), fl(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), right)
    x1, x2 = x + tw + 8, r.right() - 16 - (rw + 8 if right else 0)
    if x2 > x1 + 4:
        p.setPen(QPen(col(70 * alpha, accent), 1))
        p.drawLine(QPointF(x1, y + 8.5), QPointF(x2, y + 8.5))
        p.setPen(QPen(col(200 * alpha, accent), 1.6))
        p.drawLine(QPointF(x2 - 6, y + 8.5), QPointF(x2, y + 8.5))


def glow_text(p: QPainter, r: QRectF, flags, text: str, f: QFont, color=ICE, glow=CYAN, alpha=1.0, strength=1.0):
    flags = fl(flags)
    p.setFont(f)
    if strength > 0:
        for dx, dy, a in ((0, 0, 70), (1.2, 0, 34), (-1.2, 0, 34), (0, 1.2, 34), (0, -1.2, 34)):
            p.setPen(col(a * alpha * strength, glow))
            p.drawText(r.translated(dx, dy), flags, text)
    p.setPen(col(color.alpha() * alpha, color))
    p.drawText(r, flags, text)


def text(p: QPainter, r: QRectF, s: str, px=12, color=ICE, alpha=255, bold=False, mono=False,
         flags=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elide=True):
    flags = fl(flags)
    f = font(px, bold, mono)
    p.setFont(f)
    if elide:
        s = QFontMetricsF(f).elidedText(s, Qt.TextElideMode.ElideRight, r.width())
    p.setPen(col(alpha, color))
    p.drawText(r, flags, s)


def arc_gauge(p: QPainter, c: QPointF, radius: float, frac: float, width=6.0, color=CYAN, label="", sub="", alpha=1.0):
    """Круговая шкала на 270° с делениями (как приборы в шлеме)."""
    frac = max(0.0, min(1.0, frac or 0.0))
    rect = QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(col(45 * alpha, color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawArc(rect, 225 * 16, -270 * 16)
    p.setPen(QPen(col(40 * alpha, color), width + 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawArc(rect, 225 * 16, int(-270 * 16 * frac))
    p.setPen(QPen(col(240 * alpha, color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawArc(rect, 225 * 16, int(-270 * 16 * frac))
    # деления
    p.setPen(QPen(col(110 * alpha, color), 1))
    for i in range(11):
        a = math.radians(225 - 27 * i)
        r1, r2 = radius + width / 2 + 2, radius + width / 2 + (6 if i % 5 == 0 else 3.5)
        p.drawLine(QPointF(c.x() + r1 * math.cos(a), c.y() - r1 * math.sin(a)),
                   QPointF(c.x() + r2 * math.cos(a), c.y() - r2 * math.sin(a)))
    if label:
        glow_text(p, QRectF(c.x() - radius, c.y() - radius * 0.45, radius * 2, radius * 0.7), Qt.AlignmentFlag.AlignCenter,
                  label, font(radius * 0.5, bold=True), alpha=alpha, strength=0.8)
    if sub:
        text(p, QRectF(c.x() - radius, c.y() + radius * 0.2, radius * 2, radius * 0.45), sub, px=max(8, radius * 0.24),
             color=color, alpha=200 * alpha, flags=Qt.AlignmentFlag.AlignCenter)


def bar(p: QPainter, r: QRectF, frac: float, color=CYAN, alpha=1.0, segments=20):
    frac = max(0.0, min(1.0, frac or 0.0))
    p.fillRect(r, col(30 * alpha, color))
    w = r.width() * frac
    if w > 0:
        g = QLinearGradient(r.topLeft(), r.topRight())
        g.setColorAt(0, col(120 * alpha, color))
        g.setColorAt(1, col(245 * alpha, color))
        p.fillRect(QRectF(r.left(), r.top(), w, r.height()), g)
    if segments:
        p.setPen(QPen(col(170 * alpha, BG), 1))
        for i in range(1, segments):
            x = r.left() + r.width() * i / segments
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
    p.setPen(QPen(col(90 * alpha, color), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(r)


def sparkline(p: QPainter, r: QRectF, values, maxv=None, color=CYAN, alpha=1.0):
    vals = list(values)
    if len(vals) < 2:
        return
    mv = maxv or max(max(vals), 1e-6)
    n = len(vals)
    path = QPainterPath()
    for i, v in enumerate(vals):
        x = r.left() + r.width() * i / (n - 1)
        y = r.bottom() - r.height() * max(0.0, min(1.0, v / mv))
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    fill = QPainterPath(path)
    fill.lineTo(r.right(), r.bottom())
    fill.lineTo(r.left(), r.bottom())
    fill.closeSubpath()
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, col(90 * alpha, color))
    g.setColorAt(1, col(0, color))
    p.fillPath(fill, g)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(col(220 * alpha, color), 1.3))
    p.drawPath(path)
    p.setPen(QPen(col(40 * alpha, color), 1, Qt.PenStyle.DotLine))
    p.drawLine(QPointF(r.left(), r.top()), QPointF(r.right(), r.top()))


def arrow(p: QPainter, x: float, y: float, up: bool, color=ICE, alpha=1.0, size=7.0):
    """Маленькая стрелка ▲/▼ (рисуем сами: в шрифте может не быть такого символа)."""
    path = QPainterPath()
    h = size * 0.9
    if up:
        path.moveTo(x, y + h)
        path.lineTo(x + size / 2, y)
        path.lineTo(x + size, y + h)
    else:
        path.moveTo(x, y)
        path.lineTo(x + size / 2, y + h)
        path.lineTo(x + size, y)
    path.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(col(230 * alpha, color))
    p.drawPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)
