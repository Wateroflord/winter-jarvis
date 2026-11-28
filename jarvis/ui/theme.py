QSS = """
QWidget { background: #06121c; color: #cdf4ff; font-family: "Segoe UI"; font-size: 13px; }
QDialog, QMainWindow { background: #06121c; }
QLabel#h1 { color: #56d6ff; font-size: 20px; font-weight: 600; letter-spacing: 3px; }
QLabel#h2 { color: #56d6ff; font-size: 14px; font-weight: 600; }
QLabel#muted { color: rgba(205,244,255,150); }
QLabel#ok { color: #6effbe; }
QLabel#warn { color: #ffb040; }
QLabel#err { color: #ff5454; }
QTabWidget::pane { border: 1px solid rgba(86,214,255,90); top: -1px; }
QTabBar::tab { background: transparent; color: rgba(205,244,255,170); padding: 9px 16px; border: 1px solid transparent; }
QTabBar::tab:selected { color: #56d6ff; border: 1px solid rgba(86,214,255,90); border-bottom: 2px solid #56d6ff; }
QPushButton { background: rgba(86,214,255,28); border: 1px solid rgba(86,214,255,150); padding: 7px 14px; color: #cdf4ff; }
QPushButton:hover { background: rgba(86,214,255,70); }
QPushButton:disabled { color: rgba(205,244,255,80); border-color: rgba(86,214,255,50); }
QPushButton#primary { background: #56d6ff; color: #02131e; font-weight: 600; }
QPushButton#primary:hover { background: #8fe6ff; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { background: #0a1d2b; border: 1px solid rgba(86,214,255,110); padding: 5px 8px;
    selection-background-color: #56d6ff; selection-color: #02131e; }
QComboBox QAbstractItemView { background: #0a1d2b; border: 1px solid #56d6ff; selection-background-color: #56d6ff; selection-color: #02131e; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #56d6ff; background: rgba(86,214,255,20); }
QCheckBox::indicator:checked { background: #56d6ff; }
QSlider::groove:horizontal { height: 4px; background: rgba(86,214,255,60); }
QSlider::handle:horizontal { width: 14px; margin: -6px 0; background: #56d6ff; }
QProgressBar { border: 1px solid rgba(86,214,255,120); background: #0a1d2b; height: 14px; text-align: center; color: #cdf4ff; }
QProgressBar::chunk { background: #56d6ff; }
QGroupBox { border: 1px solid rgba(86,214,255,70); margin-top: 14px; padding: 12px 10px 10px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #56d6ff; }
QScrollArea { border: none; }
QListWidget { background: #0a1d2b; border: 1px solid rgba(86,214,255,110); }
QListWidget::item { padding: 5px 6px; }
QListWidget::item:selected { background: #56d6ff; color: #02131e; }
QMenu { background: #06121c; border: 1px solid #56d6ff; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: #56d6ff; color: #02131e; }
QToolTip { background: #0a1d2b; color: #cdf4ff; border: 1px solid #56d6ff; }
"""
