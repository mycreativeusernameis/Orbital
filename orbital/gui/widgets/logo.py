"""The ORBITAL logo mark: a planet with a tilted orbit and a satellite."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from orbital.gui.theme.tokens import COLORS


def paint_logo(painter: QPainter, rect: QRectF) -> None:
    size = min(rect.width(), rect.height())
    center = rect.center()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    planet_r = size * 0.22
    glow = QRadialGradient(center, planet_r * 2.2)
    glow.setColorAt(0.0, QColor(34, 211, 238, 70))
    glow.setColorAt(1.0, QColor(34, 211, 238, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(glow))
    painter.drawEllipse(center, planet_r * 2.2, planet_r * 2.2)

    body = QLinearGradient(center - QPointF(planet_r, planet_r), center + QPointF(planet_r, planet_r))
    body.setColorAt(0.0, QColor(COLORS.cyan))
    body.setColorAt(1.0, QColor(COLORS.violet))
    painter.setBrush(QBrush(body))
    painter.drawEllipse(center, planet_r, planet_r)

    painter.translate(center)
    painter.rotate(-28)
    orbit = QLinearGradient(QPointF(-size * 0.46, 0), QPointF(size * 0.46, 0))
    orbit.setColorAt(0.0, QColor(COLORS.violet_soft))
    orbit.setColorAt(1.0, QColor(COLORS.cyan))
    pen = QPen(QBrush(orbit), max(size * 0.055, 1.2))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    orbit_rect = QRectF(-size * 0.46, -size * 0.17, size * 0.92, size * 0.34)
    painter.drawArc(orbit_rect, 200 * 16, 300 * 16)

    angle = math.radians(-35)
    sat = QPointF(size * 0.46 * math.cos(angle), -size * 0.17 * math.sin(angle))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawEllipse(sat, size * 0.06, size * 0.06)
    painter.restore()


def logo_icon(sizes: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)) -> QIcon:
    icon = QIcon()
    for size in sizes:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS.surface_2))
        painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
        paint_logo(painter, QRectF(size * 0.08, size * 0.08, size * 0.84, size * 0.84))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class LogoMark(QWidget):
    def __init__(self, size: int = 26, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(QSize(size, size))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_logo(painter, QRectF(self.rect()))
        painter.end()
