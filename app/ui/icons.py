"""矢量图标：用 QPainter 绘制，避免依赖外部图片资源。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _pixmap(size: int = 64) -> tuple[QPixmap, QPainter, QColor]:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pix, painter, QColor("#f2f4f8")


def _pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def play_icon(color: str = "#ffffff", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    path = QPainterPath()
    s = size
    path.moveTo(s * 0.32, s * 0.22)
    path.lineTo(s * 0.32, s * 0.78)
    path.lineTo(s * 0.78, s * 0.5)
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    return QIcon(pix)


def pause_icon(color: str = "#ffffff", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    s = size
    p.drawRoundedRect(QRectF(s * 0.26, s * 0.22, s * 0.16, s * 0.56), s * 0.04, s * 0.04)
    p.drawRoundedRect(QRectF(s * 0.58, s * 0.22, s * 0.16, s * 0.56), s * 0.04, s * 0.04)
    p.end()
    return QIcon(pix)


def stop_icon(color: str = "#f2f4f8", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    s = size
    p.drawRoundedRect(QRectF(s * 0.26, s * 0.26, s * 0.48, s * 0.48), s * 0.06, s * 0.06)
    p.end()
    return QIcon(pix)


def volume_icon(muted: bool = False, color: str = "#9aa3b2", size: int = 64) -> QIcon:
    pix, p, c = _pixmap(size)
    c = QColor(color)
    p.setPen(_pen(c, size * 0.055))
    s = size
    # 喇叭主体
    path = QPainterPath()
    path.moveTo(s * 0.14, s * 0.38)
    path.lineTo(s * 0.28, s * 0.38)
    path.lineTo(s * 0.46, s * 0.24)
    path.lineTo(s * 0.46, s * 0.76)
    path.lineTo(s * 0.28, s * 0.62)
    path.lineTo(s * 0.14, s * 0.62)
    path.closeSubpath()
    p.setBrush(c)
    p.drawPath(path)
    if muted:
        p.drawLine(QPointF(s * 0.6, s * 0.38), QPointF(s * 0.84, s * 0.62))
        p.drawLine(QPointF(s * 0.84, s * 0.38), QPointF(s * 0.6, s * 0.62))
    else:
        p.drawArc(QRectF(s * 0.42, s * 0.3, s * 0.34, s * 0.4), -60 * 16, 120 * 16)
        p.drawArc(QRectF(s * 0.36, s * 0.18, s * 0.58, s * 0.64), -55 * 16, 110 * 16)
    p.end()
    return QIcon(pix)


def music_icon(color: str = "#6b7484", size: int = 128) -> QPixmap:
    pix, p, _ = _pixmap(size)
    c = QColor(color)
    s = size
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    p.drawEllipse(QRectF(s * 0.16, s * 0.64, s * 0.25, s * 0.19))
    p.drawEllipse(QRectF(s * 0.58, s * 0.56, s * 0.25, s * 0.19))
    stem = QPainterPath()
    stem.moveTo(s * 0.38, s * 0.72)
    stem.lineTo(s * 0.38, s * 0.26)
    stem.lineTo(s * 0.83, s * 0.18)
    stem.lineTo(s * 0.83, s * 0.64)
    stem.lineTo(s * 0.76, s * 0.64)
    stem.lineTo(s * 0.76, s * 0.31)
    stem.lineTo(s * 0.45, s * 0.37)
    stem.lineTo(s * 0.45, s * 0.72)
    stem.closeSubpath()
    p.drawPath(stem)
    p.end()
    return pix


def app_icon(size: int = 256) -> QIcon:
    """应用图标：蓝底 + 白色音符。"""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3b82f6"))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    p.end()
    note = music_icon("#ffffff", int(size * 0.72)).toImage()
    from PySide6.QtGui import QPainter as _P

    pin = _P(pix)
    pin.drawImage(int(size * 0.14), int(size * 0.14), note)
    pin.end()
    return QIcon(pix)


def device_icon(color: str = "#9aa3b2", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    c = QColor(color)
    s = size
    p.setPen(_pen(c, s * 0.055))
    p.setBrush(Qt.BrushStyle.NoBrush)
    # 显示器
    p.drawRoundedRect(QRectF(s * 0.16, s * 0.2, s * 0.68, s * 0.44), s * 0.06, s * 0.06)
    p.drawLine(QPointF(s * 0.5, s * 0.64), QPointF(s * 0.5, s * 0.78))
    p.drawLine(QPointF(s * 0.32, s * 0.8), QPointF(s * 0.68, s * 0.8))
    p.end()
    return QIcon(pix)


def phone_icon(color: str = "#9aa3b2", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    c = QColor(color)
    s = size
    p.setPen(_pen(c, s * 0.055))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.3, s * 0.12, s * 0.4, s * 0.76), s * 0.08, s * 0.08)
    p.setBrush(c)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(s * 0.5, s * 0.77), s * 0.035, s * 0.035)
    p.end()
    return QIcon(pix)


def gear_icon(color: str = "#9aa3b2", size: int = 64) -> QIcon:
    pix, p, _ = _pixmap(size)
    c = QColor(color)
    s = size
    p.setPen(_pen(c, s * 0.055))
    p.drawEllipse(QRectF(s * 0.38, s * 0.38, s * 0.24, s * 0.24))
    import math

    for i in range(8):
        angle = math.radians(i * 45)
        x1 = s * 0.5 + math.cos(angle) * s * 0.21
        y1 = s * 0.5 + math.sin(angle) * s * 0.21
        x2 = s * 0.5 + math.cos(angle) * s * 0.33
        y2 = s * 0.5 + math.sin(angle) * s * 0.33
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.end()
    return QIcon(pix)
