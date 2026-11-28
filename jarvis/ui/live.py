"""Окно «Перевод в реальном времени»: прозрачное, поверх всего, двигается и меняет размер.

Сверху — откуда переводить (речь вокруг / звук ПК / текст на экране), переозвучка и приглушение игры.
Пока окно закрыто, перевод выключен и ничего не грузит.
"""
from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QVBoxLayout, QWidget)

from ..livetr import SOURCES, LiveTranslator

CSS = """
QWidget#live { background: rgba(6, 16, 24, 215); border: 1px solid rgba(86, 214, 255, 160); border-radius: 10px; }
QLabel { color: #cfefff; }
QLabel#tr { color: #eafcff; font-size: 17px; }
QLabel#src { color: #6f9bb0; font-size: 11px; }
QLabel#title { color: #56d6ff; font-weight: bold; letter-spacing: 2px; }
QComboBox, QPushButton { background: #0c2230; color: #cfefff; border: 1px solid #1f5b73; border-radius: 6px; padding: 2px 8px; }
QCheckBox { color: #9fd8ea; }
"""


class RegionPicker(QWidget):
    """Полупрозрачный экран: обведи мышкой часть экрана, которую переводить."""
    picked = Signal(list)

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        geo = QRect()
        for s in QGuiApplication.screens():
            geo = geo.united(s.geometry())
        self.setGeometry(geo)
        self.a = self.b = None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        p.setPen(QColor(220, 245, 255))
        p.drawText(30, 40, "Обведи мышкой область, которую переводить. Esc — весь экран.")
        if self.a and self.b:
            r = QRect(self.a, self.b).normalized()
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(r, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(86, 214, 255), 2))
            p.drawRect(r)

    def mousePressEvent(self, e):
        self.a = self.b = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e):
        self.b = e.position().toPoint()
        self.update()

    def mouseReleaseEvent(self, _e):
        r = QRect(self.a, self.b).normalized()
        g = r.translated(self.geometry().topLeft())
        self.picked.emit([g.x(), g.y(), g.width(), g.height()] if r.width() > 20 and r.height() > 20 else [])
        self.close()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.picked.emit([])
            self.close()


class LiveWindow(QWidget):
    line = Signal(str, str)
    status = Signal(str)

    def __init__(self, app_ctx):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.ctx = app_ctx
        self.cfg = app_ctx.cfg
        self.a = app_ctx.assistant
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Джарвис — перевод")
        self.setStyleSheet(CSS)
        self.engine = LiveTranslator(self.a, self.line.emit, self.status.emit)
        self.a.live = self.engine
        self.line.connect(self._on_line)
        self.status.connect(self._on_status)
        self.lines = []
        self._drag = None
        self._picker = None

        box = QWidget(self)
        box.setObjectName("live")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 6, 10, 6)
        top = QHBoxLayout()
        title = QLabel("ПЕРЕВОД")
        title.setObjectName("title")
        self.src = QComboBox()
        for k, t in SOURCES.items():
            self.src.addItem(t, k)
        self.src.setCurrentIndex(max(0, self.src.findData(self.cfg.get("live_source") or "pc")))
        self.src.currentIndexChanged.connect(self._source_changed)
        self.region_btn = QPushButton("Область…")
        self.region_btn.setToolTip("Какую часть экрана переводить (Esc — весь экран)")
        self.region_btn.clicked.connect(self._pick_region)
        self.dub = QCheckBox("Переозвучка")
        self.dub.setChecked(bool(self.cfg.get("live_dub")))
        self.dub.toggled.connect(lambda on: self.cfg.set("live_dub", on))
        self.duck = QCheckBox("Приглушать игру")
        self.duck.setChecked(bool(self.cfg.get("live_duck", True)))
        self.duck.toggled.connect(lambda on: self.cfg.set("live_duck", on))
        close = QPushButton("✕")
        close.setFixedWidth(28)
        close.clicked.connect(lambda: self.ctx.set_live(False))
        for w in (title, self.src, self.region_btn, self.dub, self.duck):
            top.addWidget(w)
        top.addStretch(1)
        top.addWidget(close)
        v.addLayout(top)
        self.body = QVBoxLayout()
        self.body.setSpacing(2)
        v.addLayout(self.body, 1)
        self.state = QLabel("")
        self.state.setObjectName("src")
        bottom = QHBoxLayout()
        bottom.addWidget(self.state, 1)
        bottom.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        v.addLayout(bottom)
        geo = self.cfg.get("live_geo") or []
        if len(geo) == 4:
            self.setGeometry(*geo)
        else:
            g = QGuiApplication.primaryScreen().geometry()
            self.setGeometry(g.x() + g.width() // 2 - 380, g.y() + g.height() - 260, 760, 190)
        self._update_region_btn()

    # --- управление ---
    def start(self, source=""):
        if source:
            self.src.blockSignals(True)
            self.src.setCurrentIndex(max(0, self.src.findData(source)))
            self.src.blockSignals(False)
            self.cfg.set("live_source", source)
        self.show()
        self.raise_()
        self.engine.start(self.src.currentData())
        self._update_region_btn()

    def stop(self):
        self.engine.stop()
        self.hide()

    def _source_changed(self, _i):
        self.cfg.set("live_source", self.src.currentData())
        self._update_region_btn()
        if self.isVisible():
            self.engine.start(self.src.currentData())

    def _update_region_btn(self):
        self.region_btn.setVisible(self.src.currentData() == "screen")
        self.region_btn.setText("Область ✓" if self.cfg.get("live_region") else "Область…")

    def _pick_region(self):
        self._picker = RegionPicker()
        self._picker.picked.connect(lambda r: (self.cfg.set("live_region", r), self._update_region_btn()))
        self._picker.show()
        self._picker.activateWindow()

    # --- вывод ---
    def _on_status(self, s):
        self.state.setText(s)

    def _on_line(self, src, tr):
        self.lines.append((src, tr))
        del self.lines[:-4]
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.deleteLater()
        for s, t in self.lines:
            if s:
                ls = QLabel(s)
                ls.setObjectName("src")
                ls.setWordWrap(True)
                self.body.addWidget(ls)
            lt = QLabel(t)
            lt.setObjectName("tr")
            lt.setWordWrap(True)
            self.body.addWidget(lt)
        self.state.setText("")

    # --- перетаскивание ---
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self._save_geo()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._save_geo()

    def _save_geo(self):
        g = self.geometry()
        if self.isVisible():
            self.cfg.set("live_geo", [g.x(), g.y(), g.width(), g.height()])
