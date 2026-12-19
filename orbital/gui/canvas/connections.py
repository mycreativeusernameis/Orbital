"""Wires between ports: bezier geometry, state styling and animated signal flow."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject

from orbital.components.base import PortKind
from orbital.gui.canvas.analysis import WireAnalysis, WireState
from orbital.gui.canvas.ports import PortItem
from orbital.gui.canvas.style import FLOW_SPEED_PX_S, PARTICLE_SPACING_PX, key_font
from orbital.gui.theme.tokens import COLORS, LO_COLOR, SELECTION_COLOR, SIGNAL_COLOR, qcolor
from orbital.topology.connection import Connection


def wire_path(start: QPointF, start_dir: QPointF, end: QPointF, end_dir: QPointF) -> QPainterPath:
    """Cubic bezier leaving ``start`` along ``start_dir`` and entering ``end`` against ``end_dir``."""
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    distance = math.hypot(dx, dy)
    reach = min(max(distance * 0.45, 22.0), 140.0)
    forward = dx * start_dir.x() + dy * start_dir.y()
    if forward < 0:  # target lies behind the source: loop around
        reach = min(max(reach, -forward * 0.5 + 70.0), 260.0)
    path = QPainterPath(start)
    path.cubicTo(start + start_dir * reach, end + end_dir * reach, end)
    return path


class _WireStyle:
    __slots__ = ("color", "width", "dash", "glow", "particles")

    def __init__(self, color: QColor, width: float, dash: list[float] | None = None, glow: float = 0.0,
                 particles: QColor | None = None) -> None:
        self.color = color
        self.width = width
        self.dash = dash
        self.glow = glow
        self.particles = particles


def _style_for(state: WireState, is_lo: bool) -> _WireStyle:
    if state is WireState.ACTIVE:
        return _WireStyle(qcolor(SIGNAL_COLOR, 0.88), 2.0, glow=0.13, particles=QColor("#C9F6FF"))
    if state is WireState.LO:
        return _WireStyle(qcolor(LO_COLOR, 0.80), 1.8, glow=0.10, particles=QColor("#F8D4FD"))
    if state is WireState.PROBE:
        return _WireStyle(qcolor(COLORS.emerald, 0.75), 1.5, dash=[2.0, 2.6])
    if state is WireState.WARNING:
        return _WireStyle(qcolor(COLORS.amber, 0.90), 2.0, glow=0.10)
    if state is WireState.ERROR:
        return _WireStyle(qcolor(COLORS.red, 0.90), 2.0, dash=[3.0, 2.4], glow=0.08)
    if is_lo:
        return _WireStyle(qcolor(LO_COLOR, 0.38), 1.6, dash=[3.0, 2.5])
    return _WireStyle(QColor(COLORS.wire), 1.8)


class ConnectionItem(QGraphicsObject):
    """A directed connection drawn between two :class:`PortItem` anchors."""

    def __init__(self, connection: Connection, source: PortItem, target: PortItem) -> None:
        super().__init__()
        self.connection = connection
        self.source_port = source
        self.target_port = target
        self._is_lo = source.spec.kind is PortKind.LO
        self._analysis = WireAnalysis()
        self._path = QPainterPath()
        self._shape = QPainterPath()
        self._bounds = QRectF()
        self._length = 0.0
        self._phase = 0.0
        self._hover = False
        self._emphasis = False
        self._insert_target = False
        self._flow_enabled = True
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(-1)
        self.update_path()
        self._update_tooltip()

    @property
    def connection_id(self) -> str:
        return self.connection.id

    @property
    def state(self) -> WireState:
        return self._analysis.state

    @property
    def is_animated(self) -> bool:
        return self._flow_enabled and self._analysis.state in (WireState.ACTIVE, WireState.LO) and self.isVisible()

    @property
    def is_signal(self) -> bool:
        return not self._is_lo and not self.target_port.spec.tap

    def path(self) -> QPainterPath:
        return self._path

    # ----------------------------------------------------------------- geometry

    def update_path(self) -> None:
        self.prepareGeometryChange()
        self._path = wire_path(
            self.source_port.anchor(), self.source_port.direction(),
            self.target_port.anchor(), self.target_port.direction(),
        )
        stroker = QPainterPathStroker()
        stroker.setWidth(12.0)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._shape = stroker.createStroke(self._path)
        self._length = self._path.length()
        self._bounds = self._path.boundingRect().adjusted(-10, -10, 10, 10)

    def boundingRect(self) -> QRectF:  # noqa: N802
        return self._bounds

    def shape(self) -> QPainterPath:
        return self._shape

    def midpoint(self) -> QPointF:
        return self._path.pointAtPercent(0.5)

    # -------------------------------------------------------------------- state

    def set_analysis(self, analysis: WireAnalysis) -> None:
        if analysis != self._analysis:
            self._analysis = analysis
            self._update_tooltip()
            self.update()

    def set_phase(self, seconds: float) -> None:
        self._phase = seconds
        self.update()

    def set_flow_enabled(self, enabled: bool) -> None:
        if enabled != self._flow_enabled:
            self._flow_enabled = enabled
            self.update()

    def set_emphasis(self, emphasis: bool) -> None:
        if emphasis != self._emphasis:
            self._emphasis = emphasis
            self.update()

    def set_insert_target(self, active: bool) -> None:
        if active != self._insert_target:
            self._insert_target = active
            self.update()

    def _update_tooltip(self) -> None:
        source = self.source_port.node_item.label
        target = self.target_port.node_item.label
        header = f"{source} {self.source_port.spec.label} → {target} {self.target_port.spec.label}"
        detail = self._analysis.detail
        self.setToolTip(f"{header}\n{detail}" if detail else header)

    def refresh_labels(self) -> None:
        self._update_tooltip()

    # ----------------------------------------------------------------- painting

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        style = _style_for(self._analysis.state, self._is_lo)
        color = QColor(style.color)
        width = style.width
        glow = style.glow
        if self.isSelected() or self._insert_target:
            color = QColor(SELECTION_COLOR) if self.isSelected() else QColor(COLORS.emerald)
            width += 0.7
            glow = max(glow, 0.22)
        elif self._hover or self._emphasis:
            color = color.lighter(135)
            color.setAlphaF(min(1.0, color.alphaF() + 0.12))
            width += 0.5
            glow = max(glow, 0.12)

        if glow > 0:
            halo = QColor(color)
            halo.setAlphaF(glow)
            halo_pen = QPen(halo, width + 5.0)
            halo_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.strokePath(self._path, halo_pen)

        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap if style.dash is None else Qt.PenCapStyle.FlatCap)
        if style.dash is not None:
            pen.setDashPattern(style.dash)
        painter.strokePath(self._path, pen)

        if style.particles is not None and self._flow_enabled and self._length > 1.0:
            self._paint_particles(painter, style.particles)
        elif self._length > 56.0 and self._analysis.state is not WireState.PROBE:
            self._paint_chevron(painter, color)

    def _paint_particles(self, painter: QPainter, color: QColor) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        offset = (self._phase * FLOW_SPEED_PX_S) % PARTICLE_SPACING_PX
        distance = offset
        fade = 14.0
        while distance < self._length:
            alpha = min(1.0, distance / fade, (self._length - distance) / fade)
            if alpha > 0.02:
                point = self._path.pointAtPercent(self._path.percentAtLength(distance))
                dot = QColor(color)
                dot.setAlphaF(0.30 * alpha)
                painter.setBrush(dot)
                painter.drawEllipse(point, 4.2, 4.2)
                dot.setAlphaF(0.95 * alpha)
                painter.setBrush(dot)
                painter.drawEllipse(point, 1.9, 1.9)
            distance += PARTICLE_SPACING_PX

    def _paint_chevron(self, painter: QPainter, color: QColor) -> None:
        point = self._path.pointAtPercent(0.5)
        angle = self._path.angleAtPercent(0.5)
        painter.save()
        painter.translate(point)
        painter.rotate(-angle)
        pen = QPen(color, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([QPointF(-3.0, -4.0), QPointF(2.0, 0.0), QPointF(-3.0, 4.0)])
        painter.restore()

    # -------------------------------------------------------------- interaction

    def hoverEnterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().hoverLeaveEvent(event)


class WirePreviewItem(QGraphicsObject):
    """The rubber-band wire shown while the user drags a new connection."""

    NEUTRAL = "neutral"
    VALID = "valid"
    INVALID = "invalid"

    def __init__(self) -> None:
        super().__init__()
        self._path = QPainterPath()
        self._end = QPointF()
        self._validity = self.NEUTRAL
        self._message = ""
        self._kind_color = QColor(SIGNAL_COLOR)
        self._bounds = QRectF()
        self.setZValue(20)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.hide()

    def set_kind(self, kind: PortKind) -> None:
        self._kind_color = QColor(LO_COLOR if kind is PortKind.LO else SIGNAL_COLOR)

    def set_geometry(self, start: QPointF, start_dir: QPointF, end: QPointF, end_dir: QPointF) -> None:
        self.prepareGeometryChange()
        self._path = wire_path(start, start_dir, end, end_dir)
        self._end = end
        self._recompute_bounds()

    def set_validity(self, validity: str, message: str = "") -> None:
        if (validity, message) != (self._validity, self._message):
            self.prepareGeometryChange()
            self._validity = validity
            self._message = message
            self._recompute_bounds()
            self.update()

    def _message_rect(self) -> QRectF:
        if not self._message:
            return QRectF()
        width = QFontMetricsF(key_font()).horizontalAdvance(self._message) + 18
        return QRectF(self._end.x() + 14, self._end.y() + 12, width, 20)

    def _recompute_bounds(self) -> None:
        bounds = self._path.boundingRect().adjusted(-10, -10, 10, 10)
        if self._message:
            bounds = bounds.united(self._message_rect().adjusted(-2, -2, 2, 2))
        self._bounds = bounds

    def boundingRect(self) -> QRectF:  # noqa: N802
        return self._bounds

    def _color(self) -> QColor:
        if self._validity == self.VALID:
            return QColor(COLORS.emerald)
        if self._validity == self.INVALID:
            return QColor(COLORS.red)
        return QColor(self._kind_color)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self._color()
        halo = QColor(color)
        halo.setAlphaF(0.16)
        painter.strokePath(self._path, QPen(halo, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        if self._validity == self.NEUTRAL:
            pen.setDashPattern([3.0, 2.5])
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.strokePath(self._path, pen)
        painter.setPen(QPen(color, 1.6))
        painter.setBrush(QColor(COLORS.canvas))
        painter.drawEllipse(self._end, 4.5, 4.5)
        if self._message:
            rect = self._message_rect()
            painter.setPen(QPen(qcolor(color.name(), 0.55), 1.0))
            painter.setBrush(qcolor(COLORS.surface_1, 0.96))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setFont(key_font())
            painter.setPen(QColor(COLORS.text if self._validity != self.INVALID else "#FCA5A5"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._message)
