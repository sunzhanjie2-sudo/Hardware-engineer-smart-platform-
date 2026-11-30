from __future__ import annotations

import math
import os
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QWidget


PALETTE = {
    "电源设计": ("power", "#3364a0", "#eaf1fb"),
    "采样调理": ("sampling", "#a65b24", "#fbefe0"),
    "波形测量": ("wave", "#0c776c", "#e1f4ee"),
    "仿真与制板": ("chip", "#7253a1", "#f2ecfa"),
    "其他工具": ("grid", "#526579", "#eaf0f4"),
}

STYLE = """
QWidget {color:#243b47;font-size:14px;}
QWidget#shell, QScrollArea#scroll, QWidget#page {background:#f4f7f8;}
QWidget#rail {background:#142f3a;}
QWidget#softwareBar {background:#eaf0f1;}
QWidget#softwareSurface {background:#f4f7f8;}
QTabWidget#softwareTabs::pane {border:0;border-top:1px solid #cedcdf;}
QTabBar::tab {background:#edf3f4;color:#49616b;padding:7px 11px;margin:3px 1px 0;border-top-left-radius:5px;border-top-right-radius:5px;}
QTabBar::tab:selected {background:#d4e9e4;color:#16544c;}
QTabBar::tab:hover {background:#dfefeb;}
QLabel {background:transparent;}
QLabel#brand {color:#f2fbfa;font-size:18px;font-weight:700;}
QLabel#title {color:#102d37;font-size:32px;font-weight:700;}
QLabel#section {color:#193741;font-size:19px;font-weight:700;}
QLabel#cardTitle {font-size:18px;font-weight:700;}
QLabel#muted, QLabel#path {color:#566c77;}
QLabel#path {font-size:12px;}
QLabel#small {color:#506872;font-size:12px;}
QLabel#heroTitle {color:#f1faf9;font-size:24px;font-weight:700;}
QLabel#heroText {color:#d0e6e5;font-size:14px;}
QLabel#warning {color:#9b4d12;}
QFrame#card, QFrame#panel {background:white;border:1px solid #d6e2e5;border-radius:11px;}
QFrame#hero {background:#18464c;border:0;border-radius:12px;}
QFrame#divider {background:#36505a;max-height:1px;}
QPushButton {background:#ffffff;border:1px solid #c7d6db;color:#25454f;border-radius:6px;
  font-weight:600;padding:7px 13px;min-height:18px;}
QPushButton:hover {background:#ecf4f4;border-color:#88a8aa;}
QPushButton:pressed {background:#dfebed;}
QPushButton:disabled {color:#7b8b91;background:#f2f5f5;border-color:#e1e7e9;}
QPushButton#primary {color:white;background:#06766c;border-color:#06766c;}
QPushButton#primary:hover {background:#065f59;border-color:#065f59;}
QPushButton#primary:disabled {background:#9eb8b5;border-color:#9eb8b5;}
QPushButton#soft {color:#12665f;background:#eaf5f2;border-color:#d6ebe5;}
QPushButton#soft:hover {background:#d5ede6;}
QPushButton#soft:disabled {background:#f2f5f5;color:#7b8b91;border-color:#e1e7e9;}
QPushButton#nav {text-align:left;padding:11px 13px;background:transparent;color:#c4d6da;border:0;}
QPushButton#nav:hover {background:#203e48;}
QPushButton#nav:checked {background:#24555a;color:white;}
QPushButton#railLink {text-align:left;color:#c1d6da;background:transparent;border:0;font-weight:normal;}
QPushButton#more {border:0;background:transparent;padding:2px;color:#536c75;font-size:18px;}
QPushButton#more:hover {background:#eaf0f2;}
QPushButton#heroButton {background:#e2f4eb;border:0;color:#174c46;}
QPushButton#heroButton:hover {background:white;}
QLineEdit, QComboBox {background:white;color:#263e47;border:1px solid #c4d3d7;border-radius:5px;padding:6px 8px;min-height:20px;}
QComboBox {padding-right:20px;}
QLineEdit:focus, QComboBox:focus {border:1px solid #16837a;}
QTableWidget {background:white;alternate-background-color:#f5f8f9;border:1px solid #d7e2e6;border-radius:6px;
 selection-background-color:#d6eee7;selection-color:#164a43;gridline-color:#e3ebee;}
QHeaderView::section {background:#edf3f5;color:#49606c;border:0;border-bottom:1px solid #cfdde0;text-align:left;
 padding:7px 8px;font-weight:600;}
QMenu {background:white;border:1px solid #cbd9de;padding:4px;}
QMenu::item {padding:6px 18px;} QMenu::item:selected {background:#e4f1ee;}
QDialog {background:#f6f9fa;} QStatusBar {background:#eaf0f1;color:#395660;}
QToolTip {background:#fcffff;color:#193741;border:1px solid #b8cbcd;padding:5px;}
"""


def app_font():
    if not QFontDatabase.families():
        # The Windows offscreen platform does not enumerate installed fonts.
        folder = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
        for file in ("msyh.ttc", "msyhbd.ttc"):
            if (folder / file).is_file():
                QFontDatabase.addApplicationFont(str(folder / file))
    font = QFont()
    font.setFamilies(["Inter", "Microsoft YaHei UI", "Segoe UI"])
    font.setPointSize(10)
    return font


def glyph(name, color="#35535b", size=24, background=""):
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    if background:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(0, 0, 24, 24, 5, 5)
        painter.translate(2, 2)
        painter.scale(.8333, .8333)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(color), 1.55, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def line(*points):
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(*point)
        painter.drawPath(path)

    if name == "power":
        line((2, 16), (6, 16), (6, 7), (12, 7), (12, 16), (17, 16), (17, 7), (22, 7))
    elif name == "sampling":
        line((3, 7), (8, 7), (8, 4), (19, 12), (8, 20), (8, 17), (3, 17))
        line((8, 7), (8, 17))
        line((19, 12), (22, 12))
    elif name in ("wave", "brand"):
        line((2, 13), (6, 13), (9, 6), (12, 18), (16, 9), (18, 13), (22, 13))
    elif name in ("grid", "chip"):
        for x in (4, 14):
            for y in (4, 14):
                painter.drawRoundedRect(x, y, 6, 6, 1, 1)
    elif name == "windows":
        painter.drawRoundedRect(4, 5, 16, 14, 1.5, 1.5)
        line((4, 10), (20, 10))
        line((11, 10), (11, 19))
    elif name == "folder":
        line((3, 7), (3, 5), (9, 5), (11, 8), (21, 8), (21, 19), (3, 19), (3, 7))
    elif name == "plus":
        line((12, 5), (12, 19))
        line((5, 12), (19, 12))
    elif name == "launch":
        line((7, 17), (17, 7), (9, 7))
        line((17, 7), (17, 15))
    elif name == "more":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        for x in (5, 12, 19):
            painter.drawEllipse(QPointF(x, 12), 1.65, 1.65)
    elif name == "flow":
        line((4, 6), (10, 6), (10, 17), (20, 17))
        painter.drawEllipse(QPointF(4, 6), 2, 2)
        painter.drawEllipse(QPointF(20, 17), 2, 2)
    painter.end()
    return pixmap


def label(text="", style="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    widget.setWordWrap(wrap)
    return widget


def button(text, action, style="", symbol=""):
    widget = QPushButton(text)
    widget.setObjectName(style)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        color = "#e3f1ef" if style in ("primary", "nav", "railLink") else "#20685e"
        widget.setIcon(QIcon(glyph(symbol, color, 18)))
    widget.clicked.connect(action)
    return widget


class ElidedPath(QLabel):
    def __init__(self, path):
        super().__init__()
        self.path = str(path)
        self.setObjectName("path")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)
        self.setToolTip(self.path)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.path, Qt.TextElideMode.ElideMiddle, self.width() - 2))


class Trace(QWidget):
    """An illustrative scope trace used as the workflow's visual identifier."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(180, 84)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#336068"), 0.8))
        for x in range(5, 180, 18):
            p.drawLine(x, 4, x, 80)
        for y in range(6, 84, 15):
            p.drawLine(5, y, 175, y)
        p.setPen(QPen(QColor("#75d4b0"), 2.1))
        path = QPainterPath(QPointF(5, 67))
        for x in range(6, 176):
            t = max(0, x - 41)
            y = 67 if t == 0 else 29 + 38 * math.exp(-t / 16) * math.cos(t / 5) + 1.8 * math.sin(t / 2)
            path.lineTo(x, y)
        p.drawPath(path)
        p.end()
