"""Component nodes drawn on the topology canvas.

A :class:`NodeItem` shows identity (category accent, symbol, label), the key
parameters, and — once a simulation result arrives — live analysis: output level and
frequency (tag above the node), its share of the system noise temperature (meter in the
footer), issue badges, and measurement readings for instruments.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsSceneMouseEvent

from orbital.components.base import ComponentDefinition, ComponentRole, InstrumentKind, PortSide
from orbital.core.formatting import format_dbm, format_frequency, format_number, format_percent, format_temperature
from orbital.core.issues import Severity
from orbital.gui.canvas.analysis import NodeAnalysis
from orbital.gui.canvas.ports import PortItem
from orbital.gui.canvas.style import (
    NODE_HEIGHT,
    NODE_RADIUS,
    NODE_WIDTH,
    PROBE_HEIGHT,
    PROBE_WIDTH,
    TAG_GAP,
    TAG_HEIGHT,
    CanvasOptions,
    key_font,
    label_font,
    reading_font,
    tag_font,
    type_font,
    value_font,
)
from orbital.gui.canvas.symbols import paint_symbol
from orbital.gui.theme.tokens import COLORS, LO_COLOR, NOISE_COLOR, SELECTION_COLOR, SIGNAL_COLOR, category_color, qcolor
from orbital.topology.graph import Node

if TYPE_CHECKING:
    from orbital.gui.canvas.scene import TopologyScene

DIMMED_OPACITY = 0.62
_HEADER_TEXT_X = 50.0
_SEVERITY_COLORS = {Severity.WARNING: COLORS.amber, Severity.ERROR: COLORS.red}


def node_size(definition: ComponentDefinition) -> tuple[float, float]:
    if definition.role is ComponentRole.PROBE:
        return PROBE_WIDTH, PROBE_HEIGHT
    return NODE_WIDTH, NODE_HEIGHT


def _rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


class NodeItem(QGraphicsObject):
    """Visual representation of one component instance."""

    def __init__(self, node: Node, definition: ComponentDefinition, options: CanvasOptions) -> None:
        super().__init__()
        self.definition = definition
        self._options = options
        self._node_id = node.id
        self._role = definition.role
        self.width, self.height = node_size(definition)
        self._accent = category_color(definition.category)
        self._analysis = NodeAnalysis()
        self._has_result = False
        self._meter = 0.0
        self._hover = False
        self._gliding = False
        self._label = ""
        self._elided_label = ""
        self._elided_type = ""
        self._summary: tuple[tuple[str, str], ...] = ()

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setZValue(1)
        self.setTransformOriginPoint(self.width / 2, self.height / 2)

        self.ports: dict[str, PortItem] = {spec.name: PortItem(self, spec) for spec in definition.ports}
        self._place_ports()

        self._meter_animation = QVariantAnimation(self)
        self._meter_animation.setDuration(380)
        self._meter_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._meter_animation.valueChanged.connect(self._set_meter)
        self._glide = QPropertyAnimation(self, b"pos", self)
        self._glide.setDuration(260)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.finished.connect(self._end_glide)
        self._fade = QPropertyAnimation(self, b"opacity", self)
        self._fade.setDuration(220)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._grow = QPropertyAnimation(self, b"scale", self)
        self._grow.setDuration(240)
        self._grow.setEasingCurve(QEasingCurve.Type.OutBack)

        self.setPos(QPointF(*node.position))
        self.refresh(node)

    # ----------------------------------------------------------------- identity

    @property
    def node_id(self) -> str:
        return self._node_id

    @property
    def label(self) -> str:
        return self._label

    @property
    def analysis(self) -> NodeAnalysis:
        return self._analysis

    def body_rect(self) -> QRectF:
        return QRectF(0, 0, self.width, self.height)

    def scene_body_rect(self) -> QRectF:
        return self.body_rect().translated(self.pos())

    def refresh(self, node: Node) -> None:
        """Re-read label and parameters after a model change."""
        self._label = node.label
        label_room = self.width - _HEADER_TEXT_X - 24
        self._elided_label = QFontMetricsF(label_font()).elidedText(
            node.label, Qt.TextElideMode.ElideRight, label_room
        )
        type_room = self.width - _HEADER_TEXT_X - 10
        metrics = QFontMetricsF(type_font())
        type_text = self.definition.display_name
        if metrics.horizontalAdvance(type_text) > type_room:
            type_text = self.definition.short_name
        self._elided_type = metrics.elidedText(type_text, Qt.TextElideMode.ElideRight, type_room)
        self._summary = tuple(self.definition.summary(node.params))[:2]
        self._update_tooltip()
        self.update()

    # ------------------------------------------------------------------- ports

    def _place_ports(self) -> None:
        by_side: dict[PortSide, list[PortItem]] = {}
        for port in self.ports.values():
            by_side.setdefault(port.spec.side, []).append(port)
        for side, ports in by_side.items():
            count = len(ports)
            for index, port in enumerate(ports):
                fraction = (index + 1) / (count + 1)
                if side is PortSide.LEFT:
                    port.setPos(0.0, self.height * fraction)
                elif side is PortSide.RIGHT:
                    port.setPos(self.width, self.height * fraction)
                elif side is PortSide.TOP:
                    port.setPos(self.width * fraction, 0.0)
                else:
                    port.setPos(self.width * fraction, self.height)

    # ---------------------------------------------------------------- analysis

    def set_analysis(self, analysis: NodeAnalysis, *, has_result: bool = True) -> None:
        previous = self._analysis
        self._analysis = analysis
        self._has_result = has_result
        target = analysis.noise_fraction if analysis.noise_fraction is not None else 0.0
        if abs(target - self._meter) > 1e-4:
            self._meter_animation.stop()
            self._meter_animation.setStartValue(float(self._meter))
            self._meter_animation.setEndValue(float(target))
            self._meter_animation.start()
        self._set_dimmed(has_result and not analysis.in_path)
        if previous != analysis:
            self._update_tooltip()
            self.update()

    def clear_analysis(self) -> None:
        self.set_analysis(NodeAnalysis(), has_result=False)

    def _set_meter(self, value: Any) -> None:
        self._meter = float(value)
        self.update()

    def _set_dimmed(self, dimmed: bool) -> None:
        target = DIMMED_OPACITY if dimmed else 1.0
        if self._fade.state() == QPropertyAnimation.State.Running and self._fade.endValue() == target:
            return
        if abs(self.opacity() - target) < 1e-3:
            return
        self._fade.stop()
        self._fade.setStartValue(self.opacity())
        self._fade.setEndValue(target)
        self._fade.start()

    def _update_tooltip(self) -> None:
        lines = [f"<b>{self._label}</b> &nbsp;<span style='color:{COLORS.text_muted}'>"
                 f"{self.definition.display_name}</span>"]
        a = self._analysis
        if a.level_dbm is not None:
            lines.append(f"Signal {format_dbm(a.level_dbm)} at {format_frequency(a.frequency_hz)}")
        if a.snr_db is not None:
            lines.append(f"SNR {format_number(a.snr_db, 2)} dB")
        if a.noise_fraction is not None and a.noise_k is not None:
            lines.append(f"Noise contribution {format_temperature(a.noise_k, 2)} "
                         f"({format_percent(a.noise_fraction, 1)} of T<sub>sys</sub>)")
        if a.note:
            lines.append(a.note.capitalize())
        for issue in a.issues:
            color = _SEVERITY_COLORS.get(issue.severity, COLORS.text_secondary)
            lines.append(f"<span style='color:{color}'>● {issue.message}</span>")
        self.setToolTip("<br>".join(lines))

    # ----------------------------------------------------------------- motion

    def glide_to(self, target: QPointF, animate: bool = True) -> None:
        if (self.pos() - target).manhattanLength() < 0.25:
            return
        if not animate:
            self.setPos(target)
            return
        self._gliding = True
        self._glide.stop()
        self._glide.setStartValue(self.pos())
        self._glide.setEndValue(target)
        self._glide.start()

    def _end_glide(self) -> None:
        self._gliding = False

    @property
    def gliding(self) -> bool:
        return self._gliding

    def animate_in(self) -> None:
        """Short scale/fade entrance for components added by the user."""
        self._fade.stop()
        self.setOpacity(0.0)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self.setScale(0.9)
        self._grow.setStartValue(0.9)
        self._grow.setEndValue(1.0)
        self._grow.start()

    # --------------------------------------------------------------- geometry

    def boundingRect(self) -> QRectF:  # noqa: N802
        top = TAG_HEIGHT + TAG_GAP + 4 if self._shows_tag() else 10
        return QRectF(-10, -top, self.width + 20, self.height + top + 16)

    def shape(self) -> QPainterPath:
        return _rounded(self.body_rect(), NODE_RADIUS)

    def _shows_tag(self) -> bool:
        return self._options.show_level_tags and self._role in (ComponentRole.SOURCE, ComponentRole.STAGE)

    def options_changed(self) -> None:
        self.prepareGeometryChange()
        self.update()

    # ---------------------------------------------------------------- painting

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        rect = self.body_rect()
        a = self._analysis
        selected = self.isSelected()

        self._paint_shadow(painter, rect)
        if selected:
            painter.setPen(QPen(qcolor(SELECTION_COLOR, 0.30), 6.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), NODE_RADIUS + 1, NODE_RADIUS + 1)

        gradient = QLinearGradient(0, 0, 0, rect.height())
        gradient.setColorAt(0.0, QColor("#172030"))
        gradient.setColorAt(1.0, QColor("#111822"))
        painter.setBrush(gradient)
        painter.setPen(QPen(self._border_color(selected), 1.2 if selected or a.severity else 1.0))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), NODE_RADIUS, NODE_RADIUS)

        # Inner top highlight and category accent bar.
        painter.setPen(QPen(QColor(255, 255, 255, 13), 1.0))
        painter.drawLine(QPointF(NODE_RADIUS, 1.5), QPointF(rect.width() - NODE_RADIUS, 1.5))
        painter.save()
        painter.setClipPath(_rounded(rect, NODE_RADIUS))
        accent = QColor(self._accent)
        accent.setAlphaF(0.95 if a.in_path or not self._has_result else 0.55)
        painter.fillRect(QRectF(0, 0, 3, rect.height()), accent)
        painter.restore()

        self._paint_header(painter)
        painter.setPen(QPen(QColor(COLORS.border), 1.0))
        painter.drawLine(QPointF(12, 52.5), QPointF(rect.width() - 12, 52.5))
        if self._role is ComponentRole.PROBE:
            self._paint_probe(painter)
        else:
            self._paint_summary(painter)
            self._paint_footer(painter)
        if a.severity is not None and a.severity > Severity.INFO:
            self._paint_badge(painter, a.severity)
        if self._shows_tag() and a.level_dbm is not None:
            self._paint_level_tag(painter)

    def _paint_shadow(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, alpha in ((7.0, 0.07), (4.0, 0.10), (1.8, 0.18)):
            painter.setBrush(QColor(0, 0, 0, int(255 * alpha)))
            grown = rect.adjusted(-spread * 0.5, spread * 0.15, spread * 0.5, spread * 0.9)
            painter.drawRoundedRect(grown, NODE_RADIUS + spread * 0.5, NODE_RADIUS + spread * 0.5)

    def _border_color(self, selected: bool) -> QColor:
        if selected:
            return QColor(SELECTION_COLOR)
        severity = self._analysis.severity
        if severity is Severity.ERROR:
            return qcolor(COLORS.red, 0.85)
        if severity is Severity.WARNING:
            return qcolor(COLORS.amber, 0.70)
        if self._hover:
            return QColor("#3A4860")
        return QColor(COLORS.border_strong)

    def _paint_header(self, painter: QPainter) -> None:
        chip = QRectF(12, 12, 30, 30)
        painter.setPen(QPen(qcolor(self._accent.name(), 0.30), 1.0))
        painter.setBrush(qcolor(self._accent.name(), 0.09))
        painter.drawRoundedRect(chip, 6, 6)
        paint_symbol(painter, self.definition.symbol, chip.adjusted(4.5, 4.5, -4.5, -4.5), self._accent, 1.35)

        painter.setFont(label_font())
        painter.setPen(QColor(COLORS.text))
        painter.drawText(QRectF(_HEADER_TEXT_X, 10, self.width - _HEADER_TEXT_X - 24, 19),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._elided_label)
        painter.setFont(type_font())
        painter.setPen(QColor(COLORS.text_muted))
        painter.drawText(QRectF(_HEADER_TEXT_X, 28, self.width - _HEADER_TEXT_X - 10, 15),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._elided_type)

    def _paint_key_value(self, painter: QPainter, x: float, y: float, key: str, value: str,
                         value_color: str = COLORS.text) -> float:
        painter.setFont(key_font())
        painter.setPen(QColor(COLORS.text_muted))
        key_width = QFontMetricsF(key_font()).horizontalAdvance(key)
        painter.drawText(QRectF(x, y, key_width + 1, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, key)
        painter.setFont(value_font())
        painter.setPen(QColor(value_color))
        value_x = x + key_width + 5
        value_width = QFontMetricsF(value_font()).horizontalAdvance(value)
        painter.drawText(QRectF(value_x, y, value_width + 2, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, value)
        return value_x + value_width

    def _paint_summary(self, painter: QPainter) -> None:
        x = 12.0
        for index, (key, value) in enumerate(self._summary):
            if index:
                x = max(87.0, x + 10.0)
            x = self._paint_key_value(painter, x, 58, key, value)

    def _paint_footer(self, painter: QPainter) -> None:
        a = self._analysis
        y = 77.0
        if self._role is ComponentRole.LO_SOURCE:
            connected = a.note is not None
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(LO_COLOR) if connected else qcolor(COLORS.text_disabled))
            painter.drawEllipse(QPointF(15, y + 7), 2.6, 2.6)
            painter.setFont(key_font())
            painter.setPen(QColor(COLORS.text_secondary if connected else COLORS.text_muted))
            text = a.note if connected else ("not driving a mixer" if self._has_result else "")
            painter.drawText(QRectF(23, y, self.width - 35, 14),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text or "")
            return
        if not self._options.show_noise_meters:
            return
        painter.setFont(key_font())
        painter.setPen(QColor(COLORS.text_muted))
        painter.drawText(QRectF(12, y, 40, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Noise")
        track = QRectF(52, y + 5, self.width - 52 - 52, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS.surface_4))
        painter.drawRoundedRect(track, 2, 2)
        if a.noise_fraction is not None and self._meter > 0:
            width = max(2.5, track.width() * min(self._meter, 1.0))
            fill = QRectF(track.left(), track.top(), width, track.height())
            gradient = QLinearGradient(fill.topLeft(), fill.topRight())
            if a.dominant:
                gradient.setColorAt(0.0, QColor(COLORS.violet))
                gradient.setColorAt(1.0, QColor(COLORS.fuchsia))
            else:
                gradient.setColorAt(0.0, qcolor(NOISE_COLOR, 0.75))
                gradient.setColorAt(1.0, qcolor(COLORS.violet_soft, 0.9))
            painter.setBrush(gradient)
            painter.drawRoundedRect(fill, 2, 2)
        painter.setFont(value_font())
        painter.setPen(QColor(COLORS.violet_soft if a.dominant else COLORS.text_secondary))
        if a.noise_fraction is None:
            text = "—"
        elif a.noise_fraction < 0.001:
            text = "<0.1 %"
        else:
            text = format_percent(a.noise_fraction, 1)
        painter.drawText(QRectF(self.width - 50, y, 38, 14),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)

    def _paint_probe(self, painter: QPainter) -> None:
        a = self._analysis
        reading = a.reading
        if a.trace:
            self._paint_trace(painter, QRectF(self.width - 62, 57, 50, 17), a.trace)
        if reading is None:
            painter.setFont(key_font())
            painter.setPen(QColor(COLORS.text_muted))
            message = "Tap a chain output to measure" if self._has_result else ""
            painter.drawText(QRectF(12, 58, self.width - 24, 30), Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, message)
            return
        power = reading.total_power_dbm if self.definition.instrument is InstrumentKind.POWER \
            else reading.signal_power_dbm  # type: ignore[attr-defined]
        painter.setFont(reading_font())
        painter.setPen(QColor(COLORS.text))
        number = format_number(power, 1)
        number_width = QFontMetricsF(reading_font()).horizontalAdvance(number)
        painter.drawText(QRectF(12, 56, number_width + 2, 20),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, number)
        painter.setFont(key_font())
        painter.setPen(QColor(COLORS.text_muted))
        painter.drawText(QRectF(12 + number_width + 4, 60, 30, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "dBm")
        self._paint_key_value(painter, 12, 78, "SNR", f"{format_number(reading.snr_db, 1)} dB", COLORS.emerald)
        painter.setFont(value_font())
        painter.setPen(QColor(COLORS.text_secondary))
        painter.drawText(QRectF(self.width - 92, 78, 80, 14),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         format_frequency(reading.frequency_hz, 2))

    def _paint_trace(self, painter: QPainter, area: QRectF, trace: tuple[float, ...]) -> None:
        count = len(trace)
        if count < 2:
            return
        step = area.width() / (count - 1)
        points = [QPointF(area.left() + i * step, area.bottom() - v * area.height()) for i, v in enumerate(trace)]
        fill = QPolygonF([QPointF(area.left(), area.bottom()), *points, QPointF(area.right(), area.bottom())])
        gradient = QLinearGradient(0, area.top(), 0, area.bottom())
        gradient.setColorAt(0.0, qcolor(COLORS.emerald, 0.20))
        gradient.setColorAt(1.0, qcolor(COLORS.emerald, 0.02))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPolygon(fill)
        painter.setPen(QPen(qcolor(COLORS.emerald, 0.45), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))

    def _paint_badge(self, painter: QPainter, severity: Severity) -> None:
        color = _SEVERITY_COLORS[severity]
        center = QPointF(self.width - 15, 16)
        painter.setPen(QPen(qcolor(color, 0.9), 1.2))
        painter.setBrush(qcolor(color, 0.16))
        painter.drawEllipse(center, 7, 7)
        painter.setPen(QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if severity is Severity.ERROR:
            d = 2.6
            painter.drawLine(QPointF(center.x() - d, center.y() - d), QPointF(center.x() + d, center.y() + d))
            painter.drawLine(QPointF(center.x() - d, center.y() + d), QPointF(center.x() + d, center.y() - d))
        else:
            painter.drawLine(QPointF(center.x(), center.y() - 3.6), QPointF(center.x(), center.y() + 0.8))
            painter.drawPoint(QPointF(center.x(), center.y() + 3.3))

    def _paint_level_tag(self, painter: QPainter) -> None:
        a = self._analysis
        level = format_dbm(a.level_dbm, 1)
        frequency = format_frequency(a.frequency_hz, 3)
        metrics = QFontMetricsF(tag_font())
        level_width = metrics.horizontalAdvance(level)
        frequency_width = metrics.horizontalAdvance(frequency)
        width = level_width + frequency_width + 30
        tag = QRectF((self.width - width) / 2, -TAG_HEIGHT - TAG_GAP, width, TAG_HEIGHT)
        painter.setPen(QPen(QColor(COLORS.border_strong), 1.0))
        painter.setBrush(qcolor(COLORS.surface_1, 0.94))
        painter.drawRoundedRect(tag, TAG_HEIGHT / 2, TAG_HEIGHT / 2)
        painter.setFont(tag_font())
        x = tag.left() + 10
        painter.setPen(QColor(SIGNAL_COLOR))
        painter.drawText(QRectF(x, tag.top(), level_width + 1, TAG_HEIGHT), Qt.AlignmentFlag.AlignVCenter, level)
        x += level_width + 5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS.text_disabled))
        painter.drawEllipse(QPointF(x + 0.5, tag.center().y()), 1.4, 1.4)
        x += 5
        painter.setPen(QColor(COLORS.text_secondary))
        painter.drawText(QRectF(x, tag.top(), frequency_width + 1, TAG_HEIGHT), Qt.AlignmentFlag.AlignVCenter,
                         frequency)
        # A short stem connecting the tag to the node.
        painter.setPen(QPen(QColor(COLORS.border_strong), 1.0))
        painter.drawLine(QPointF(self.width / 2, tag.bottom()), QPointF(self.width / 2, 0))

    # ------------------------------------------------------------ interaction

    def _scene(self) -> TopologyScene | None:
        return self.scene()  # type: ignore[return-value]

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # noqa: N802
        scene = self._scene()
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and scene is not None:
            if not self._gliding and scene.is_dragging_nodes:
                x, y = self._options.snap(value.x(), value.y())
                return QPointF(x, y)
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and scene is not None:
            scene.node_geometry_changed(self)
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.setZValue(2 if value else 1)
        return super().itemChange(change, value)

    def hoverEnterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        scene = self._scene()
        if scene is not None:
            scene.set_hovered_node(self._node_id)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        scene = self._scene()
        if scene is not None:
            scene.set_hovered_node(None)
        super().hoverLeaveEvent(event)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        scene = self._scene()
        if scene is not None and event.button() == Qt.MouseButton.LeftButton:
            scene.node_double_clicked.emit(self._node_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class GhostItem(QGraphicsObject):
    """Translucent preview of a component being dragged in from the library."""

    def __init__(self, definition: ComponentDefinition) -> None:
        super().__init__()
        self.definition = definition
        self.width, self.height = node_size(definition)
        self._accent = category_color(definition.category)
        self.setZValue(10)
        self.setOpacity(0.9)

    def boundingRect(self) -> QRectF:  # noqa: N802
        return QRectF(-2, -2, self.width + 4, self.height + 4)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width, self.height)
        pen = QPen(qcolor(self._accent.name(), 0.8), 1.3, Qt.PenStyle.DashLine)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(qcolor(COLORS.surface_2, 0.78))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), NODE_RADIUS, NODE_RADIUS)
        chip = QRectF(12, 12, 30, 30)
        painter.setPen(QPen(qcolor(self._accent.name(), 0.3), 1.0))
        painter.setBrush(qcolor(self._accent.name(), 0.1))
        painter.drawRoundedRect(chip, 6, 6)
        paint_symbol(painter, self.definition.symbol, chip.adjusted(4.5, 4.5, -4.5, -4.5), self._accent, 1.35)
        painter.setFont(label_font())
        painter.setPen(QColor(COLORS.text))
        painter.drawText(QRectF(_HEADER_TEXT_X, 10, self.width - 60, 19),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.definition.short_name)
        painter.setFont(type_font())
        painter.setPen(QColor(COLORS.text_muted))
        painter.drawText(QRectF(_HEADER_TEXT_X, 28, self.width - 60, 15),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Drop to add")
