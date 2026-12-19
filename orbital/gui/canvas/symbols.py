"""Vector schematic symbols for components.

Each symbol is drawn with ``QPainterPath`` in a unit square, so it stays crisp at any
zoom level and can be reused for canvas nodes, library entries and drag pixmaps.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap

from orbital.gui.theme.fonts import ui_family

SymbolPainter = Callable[[QPainter, float, QColor], None]


def _p(x: float, y: float, s: float) -> QPointF:
    return QPointF(x * s, y * s)


def _wave(path: QPainterPath, x0: float, x1: float, y: float, amp: float, s: float, cycles: float = 1.0) -> None:
    steps = 28
    for i in range(steps + 1):
        t = i / steps
        x = x0 + (x1 - x0) * t
        point = _p(x, y - amp * math.sin(2 * math.pi * cycles * t), s)
        if i == 0:
            path.moveTo(point)
        else:
            path.lineTo(point)


def _fill(color: QColor, alpha: float) -> QColor:
    fill = QColor(color)
    fill.setAlphaF(alpha)
    return fill


def _antenna(painter: QPainter, s: float, color: QColor) -> None:
    # Parabolic dish tilted toward the upper right, with feed arm, stand and wavefronts.
    painter.save()
    painter.translate(0.40 * s, 0.56 * s)
    painter.rotate(45)
    dish = QPainterPath()
    dish.moveTo(QPointF(-0.34 * s, -0.04 * s))
    dish.quadTo(QPointF(0.0, 0.30 * s), QPointF(0.34 * s, -0.04 * s))
    dish.closeSubpath()
    painter.setBrush(_fill(color, 0.18))
    painter.drawPath(dish)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(QPointF(0.0, 0.12 * s), QPointF(0.0, -0.28 * s))
    painter.setBrush(color)
    painter.drawEllipse(QPointF(0.0, -0.31 * s), 0.05 * s, 0.05 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.restore()
    painter.drawLine(_p(0.31, 0.67, s), _p(0.26, 0.90, s))
    painter.drawLine(_p(0.14, 0.90, s), _p(0.40, 0.90, s))
    for radius in (0.15, 0.25):
        rect = QRectF(_p(0.63 - radius, 0.33 - radius, s), _p(0.63 + radius, 0.33 + radius, s))
        painter.drawArc(rect, 8 * 16, 74 * 16)


def _cable(painter: QPainter, s: float, color: QColor) -> None:
    painter.drawLine(_p(0.24, 0.32, s), _p(0.88, 0.32, s))
    painter.drawLine(_p(0.24, 0.68, s), _p(0.88, 0.68, s))
    painter.drawLine(_p(0.88, 0.32, s), _p(0.88, 0.68, s))
    dashed = QPen(painter.pen())
    dashed.setStyle(Qt.PenStyle.DashLine)
    painter.save()
    painter.setPen(dashed)
    painter.drawLine(_p(0.40, 0.50, s), _p(0.84, 0.50, s))
    painter.restore()
    painter.setBrush(_fill(color, 0.16))
    painter.drawEllipse(_p(0.24, 0.50, s), 0.18 * s, 0.18 * s)
    painter.setBrush(color)
    painter.drawEllipse(_p(0.24, 0.50, s), 0.05 * s, 0.05 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _tline(painter: QPainter, s: float, color: QColor) -> None:
    painter.drawLine(_p(0.08, 0.34, s), _p(0.92, 0.34, s))
    painter.drawLine(_p(0.08, 0.66, s), _p(0.92, 0.66, s))
    path = QPainterPath()
    for x in (0.26, 0.50, 0.74):
        path.moveTo(_p(x, 0.34, s))
        path.lineTo(_p(x, 0.42, s))
        path.lineTo(_p(x - 0.05, 0.46, s))
        path.lineTo(_p(x + 0.05, 0.54, s))
        path.lineTo(_p(x, 0.58, s))
        path.lineTo(_p(x, 0.66, s))
    painter.drawPath(path)


def _bandpass(painter: QPainter, s: float, color: QColor) -> None:
    painter.setBrush(_fill(color, 0.10))
    painter.drawRoundedRect(QRectF(_p(0.08, 0.14, s), _p(0.92, 0.86, s)), 0.08 * s, 0.08 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for y in (0.32, 0.50, 0.68):
        path = QPainterPath()
        _wave(path, 0.24, 0.76, y, 0.06, s)
        painter.drawPath(path)
    painter.drawLine(_p(0.44, 0.40, s), _p(0.56, 0.24, s))
    painter.drawLine(_p(0.44, 0.76, s), _p(0.56, 0.60, s))


def _attenuator(painter: QPainter, s: float, color: QColor) -> None:
    painter.setBrush(_fill(color, 0.10))
    painter.drawRoundedRect(QRectF(_p(0.08, 0.24, s), _p(0.92, 0.76, s)), 0.07 * s, 0.07 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(_p(0.18, 0.50, s))
    points = [0.26, 0.34, 0.42, 0.50, 0.58, 0.66, 0.74]
    for index, x in enumerate(points):
        path.lineTo(_p(x, 0.38 if index % 2 == 0 else 0.62, s))
    path.lineTo(_p(0.82, 0.50, s))
    painter.drawPath(path)


def _triangle(painter: QPainter, s: float, color: QColor) -> None:
    path = QPainterPath()
    path.moveTo(_p(0.16, 0.12, s))
    path.lineTo(_p(0.88, 0.50, s))
    path.lineTo(_p(0.16, 0.88, s))
    path.closeSubpath()
    painter.setBrush(_fill(color, 0.14))
    painter.drawPath(path)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _amplifier(painter: QPainter, s: float, color: QColor) -> None:
    _triangle(painter, s, color)
    painter.drawLine(_p(0.30, 0.50, s), _p(0.50, 0.50, s))
    painter.drawLine(_p(0.40, 0.40, s), _p(0.40, 0.60, s))


def _lna(painter: QPainter, s: float, color: QColor) -> None:
    _triangle(painter, s, color)
    path = QPainterPath()
    _wave(path, 0.26, 0.56, 0.50, 0.07, s, cycles=1.5)
    painter.drawPath(path)


def _if_amplifier(painter: QPainter, s: float, color: QColor) -> None:
    _triangle(painter, s, color)
    font = QFont(ui_family())
    font.setPixelSize(max(int(0.26 * s), 6))
    font.setWeight(QFont.Weight.Bold)
    painter.save()
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(QRectF(_p(0.18, 0.30, s), _p(0.62, 0.70, s)), Qt.AlignmentFlag.AlignCenter, "IF")
    painter.restore()


def _mixer(painter: QPainter, s: float, color: QColor) -> None:
    painter.setBrush(_fill(color, 0.14))
    painter.drawEllipse(_p(0.50, 0.50, s), 0.36 * s, 0.36 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    d = 0.36 / math.sqrt(2.0)
    painter.drawLine(_p(0.50 - d, 0.50 - d, s), _p(0.50 + d, 0.50 + d, s))
    painter.drawLine(_p(0.50 - d, 0.50 + d, s), _p(0.50 + d, 0.50 - d, s))


def _oscillator(painter: QPainter, s: float, color: QColor) -> None:
    painter.setBrush(_fill(color, 0.14))
    painter.drawEllipse(_p(0.50, 0.50, s), 0.36 * s, 0.36 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    _wave(path, 0.28, 0.72, 0.50, 0.13, s)
    painter.drawPath(path)


def _spectrum_analyzer(painter: QPainter, s: float, color: QColor) -> None:
    painter.setBrush(_fill(color, 0.10))
    painter.drawRoundedRect(QRectF(_p(0.06, 0.14, s), _p(0.94, 0.86, s)), 0.07 * s, 0.07 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    trace = [(0.14, 0.70), (0.24, 0.67), (0.32, 0.71), (0.40, 0.64), (0.46, 0.34), (0.54, 0.30),
             (0.60, 0.62), (0.68, 0.69), (0.78, 0.66), (0.86, 0.70)]
    path.moveTo(_p(*trace[0], s))
    for x, y in trace[1:]:
        path.lineTo(_p(x, y, s))
    painter.drawPath(path)


def _power_meter(painter: QPainter, s: float, color: QColor) -> None:
    rect = QRectF(_p(0.12, 0.24, s), _p(0.88, 1.00, s))
    painter.setBrush(_fill(color, 0.10))
    path = QPainterPath()
    path.moveTo(_p(0.12, 0.62, s))
    path.arcTo(rect, 180, -180)
    path.closeSubpath()
    painter.drawPath(path)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    center = _p(0.50, 0.62, s)
    for angle in (150, 115, 80, 45):
        rad = math.radians(angle)
        outer = QPointF(center.x() + 0.36 * s * math.cos(rad), center.y() - 0.36 * s * math.sin(rad))
        inner = QPointF(center.x() + 0.29 * s * math.cos(rad), center.y() - 0.29 * s * math.sin(rad))
        painter.drawLine(inner, outer)
    rad = math.radians(58)
    painter.drawLine(center, QPointF(center.x() + 0.30 * s * math.cos(rad), center.y() - 0.30 * s * math.sin(rad)))
    painter.setBrush(color)
    painter.drawEllipse(center, 0.045 * s, 0.045 * s)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _fallback(painter: QPainter, s: float, color: QColor) -> None:
    painter.drawRoundedRect(QRectF(_p(0.12, 0.2, s), _p(0.88, 0.8, s)), 0.08 * s, 0.08 * s)


SYMBOLS: dict[str, SymbolPainter] = {
    "antenna": _antenna,
    "cable": _cable,
    "tline": _tline,
    "bandpass": _bandpass,
    "attenuator": _attenuator,
    "amplifier": _amplifier,
    "lna": _lna,
    "if_amplifier": _if_amplifier,
    "mixer": _mixer,
    "oscillator": _oscillator,
    "spectrum_analyzer": _spectrum_analyzer,
    "power_meter": _power_meter,
}


def paint_symbol(painter: QPainter, symbol: str, rect: QRectF, color: QColor, stroke: float = 1.5) -> None:
    """Draw ``symbol`` centred in ``rect`` (square area) with the given colour."""
    size = min(rect.width(), rect.height())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(rect.center().x() - size / 2.0, rect.center().y() - size / 2.0)
    pen = QPen(color, stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    SYMBOLS.get(symbol, _fallback)(painter, size, color)
    painter.restore()


def symbol_pixmap(symbol: str, color: QColor, size: int, ratio: float = 2.0, stroke: float = 1.5) -> QPixmap:
    pixmap = QPixmap(int(size * ratio), int(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(ratio)
    painter = QPainter(pixmap)
    paint_symbol(painter, symbol, QRectF(0, 0, size, size), color, stroke)
    painter.end()
    return pixmap
