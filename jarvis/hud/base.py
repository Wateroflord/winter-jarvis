"""Окно-виджет HUD: прозрачное, поверх всех окон, мышь проходит насквозь.

В режиме настройки виджет можно перетаскивать, менять размер колёсиком и скрывать крестиком.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import style as S

FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)


class HudWindow(QWidget):
    wid = "base"
    title = "Виджет"
    base_w, base_h = 230, 100
    default_pos = (0.5, 0.5)       # доля ширины/высоты экрана (левый верхний угол)
    default_on = True
    animated = False               # перерисовывать 30 раз в секунду
    auto_hide = False              # ничего не рисовать, когда нечего показывать

    def __init__(self, hub):
        super().__init__(None, FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.hub = hub
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setWindowTitle(f"Jarvis HUD — {self.title}")
        self.scale = 1.0
        self.edit = False
        self._drag = None
        self.apply_scale(1.0)

    # --- размеры и режим -----------------------------------------------------------------------
    def apply_scale(self, s):
        self.scale = max(0.5, min(3.0, float(s)))
        self.setFixedSize(int(round(self.base_w * self.scale)), int(round(self.base_h * self.scale)))
        self.update()

    def set_edit(self, on: bool):
        if on == self.edit:
            return
        self.edit = on
        was = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, not on)
        if was:
            self.show()
        self.update()

    @property
    def alpha(self):
        return float(self.hub.opacity)

    # --- рисование ------------------------------------------------------------------------------
    def has_content(self) -> bool:
        return True

    def paintEvent(self, _e):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.scale(self.scale, self.scale)
            r = QRectF(0, 0, self.base_w, self.base_h)
            if self.edit:
                p.fillRect(r, S.col(28, S.BG))
            if self.edit or not self.auto_hide or self.has_content():
                self.paint(p, r)
            if self.edit:
                self._paint_edit(p, r)
        finally:
            p.end()

    def paint(self, p: QPainter, r: QRectF):  # переопределяют виджеты
        S.panel(p, r)
        S.header(p, r, self.title)

    def _close_rect(self):
        return QRectF(self.base_w - 22, 2, 20, 20)

    def _paint_edit(self, p, r):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(S.col(200, S.ORANGE), 1.2, Qt.PenStyle.DashLine))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        cr = self._close_rect()
        p.fillRect(cr, S.col(200, S.BG))
        p.setPen(QPen(S.col(255, S.ORANGE), 1.6))
        p.drawLine(QPointF(cr.left() + 6, cr.top() + 6), QPointF(cr.right() - 6, cr.bottom() - 6))
        p.drawLine(QPointF(cr.right() - 6, cr.top() + 6), QPointF(cr.left() + 6, cr.bottom() - 6))
        S.text(p, QRectF(4, r.bottom() - 15, r.width() - 8, 13), f"{self.title} · {int(self.scale * 100)}%  (колёсико — размер)",
               px=9, color=S.ORANGE, alpha=230)

    # --- мышь (только в режиме настройки) -------------------------------------------------------
    def mousePressEvent(self, e):
        if not self.edit or e.button() != Qt.MouseButton.LeftButton:
            return
        pos = QPointF(e.position().x() / self.scale, e.position().y() / self.scale)
        if self._close_rect().contains(pos):
            self.hub.set_widget_on(self.wid, False)
            return
        self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self.edit and self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):
        if self._drag is not None:
            self._drag = None
            self.hub.save_layout()

    def wheelEvent(self, e):
        if not self.edit:
            return
        step = 0.05 if e.angleDelta().y() > 0 else -0.05
        center = self.frameGeometry().center()
        self.apply_scale(round(self.scale + step, 2))
        self.move(center - self.rect().center())
        self.hub.save_layout()
