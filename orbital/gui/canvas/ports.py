"""Connection ports drawn on the edges of component nodes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsSceneMouseEvent

from orbital.components.base import PortKind, PortSide, PortSpec
from orbital.gui.canvas.style import PORT_RADIUS, port_label_font
from orbital.gui.theme.tokens import COLORS, LO_COLOR, SIGNAL_COLOR, qcolor

if TYPE_CHECKING:
    from orbital.gui.canvas.nodes import NodeItem

_PLAIN_LABELS = frozenset({"IN", "OUT"})
_LABEL_RECTS = {
    PortSide.LEFT: (QRectF(-44, -19, 36, 12), Qt.AlignmentFlag.AlignRight),
    PortSide.RIGHT: (QRectF(8, -19, 36, 12), Qt.AlignmentFlag.AlignLeft),
    PortSide.TOP: (QRectF(9, -17, 36, 12), Qt.AlignmentFlag.AlignLeft),
    PortSide.BOTTOM: (QRectF(9, 4, 36, 12), Qt.AlignmentFlag.AlignLeft),
}

_DIRECTIONS = {
    PortSide.LEFT: QPointF(-1.0, 0.0),
    PortSide.RIGHT: QPointF(1.0, 0.0),
    PortSide.TOP: QPointF(0.0, -1.0),
    PortSide.BOTTOM: QPointF(0.0, 1.0),
}


def port_color(spec: PortSpec) -> QColor:
    if spec.tap:
        return QColor(COLORS.emerald)
    return QColor(LO_COLOR if spec.kind is PortKind.LO else SIGNAL_COLOR)


class PortItem(QGraphicsObject):
    """A port circle. Dragging from it starts a connection (handled by the scene)."""

    def __init__(self, node_item: NodeItem, spec: PortSpec) -> None:
        super().__init__(node_item)
        self.node_item = node_item
        self.spec = spec
        self._hover = False
        self._connected = False
        self._highlight: str | None = None  # "ok" | "bad" | None
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setZValue(3)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresParentOpacity, False)
        self._label_rect: QRectF | None = None
        self._label_align = Qt.AlignmentFlag.AlignLeft
        if spec.label not in _PLAIN_LABELS and len(node_item.definition.ports) > 2:
            rect, align = _LABEL_RECTS[spec.side]
            self._label_rect, self._label_align = rect, align
        self.setToolTip(f"{spec.label} · {'LO' if spec.kind is PortKind.LO else 'signal'} "
                        f"{'input' if spec.is_input else 'output'}")

    # ----------------------------------------------------------- geometry

    def boundingRect(self) -> QRectF:  # noqa: N802
        bounds = QRectF(-11, -11, 22, 22)
        return bounds.united(self._label_rect) if self._label_rect is not None else bounds

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), 9, 9)
        return path

    @property
    def node_id(self) -> str:
        return self.node_item.node_id

    def anchor(self) -> QPointF:
        return self.scenePos()

    def direction(self) -> QPointF:
        return _DIRECTIONS[self.spec.side]

    # -------------------------------------------------------------- state

    def set_connected(self, connected: bool) -> None:
        if connected != self._connected:
            self._connected = connected
            self.update()

    def set_highlight(self, highlight: str | None) -> None:
        if highlight != self._highlight:
            self._highlight = highlight
            self.update()

    # ------------------------------------------------------------ painting

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = port_color(self.spec)
        if self._label_rect is not None:
            painter.setFont(port_label_font())
            painter.setPen(qcolor(color.name(), 0.75))
            painter.drawText(self._label_rect, self._label_align | Qt.AlignmentFlag.AlignVCenter, self.spec.label)
        radius = PORT_RADIUS + (1.6 if (self._hover or self._highlight == "ok") else 0.0)
        if self._highlight == "ok":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(COLORS.emerald, 0.28))
            painter.drawEllipse(QPointF(0, 0), radius + 4.5, radius + 4.5)
            color = QColor(COLORS.emerald)
        elif self._highlight == "bad":
            color = qcolor(COLORS.text_disabled, 1.0)
        elif self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(color.name(), 0.22))
            painter.drawEllipse(QPointF(0, 0), radius + 4, radius + 4)
        painter.setPen(QPen(color, 1.7))
        painter.setBrush(color if self._connected else QColor(COLORS.canvas))
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        if self._connected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS.canvas))
            painter.drawEllipse(QPointF(0, 0), radius * 0.34, radius * 0.34)

    # --------------------------------------------------------- interaction

    def hoverEnterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.scene() is not None:
            self.scene().begin_wire(self, event.scenePos())  # type: ignore[attr-defined]
            event.accept()
            return
        event.ignore()

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if self.scene() is not None:
            self.scene().update_wire(event.scenePos())  # type: ignore[attr-defined]

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.scene() is not None:
            self.scene().end_wire(event.scenePos())  # type: ignore[attr-defined]
