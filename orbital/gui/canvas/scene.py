"""The topology editor scene.

``TopologyScene`` mirrors the :class:`DocumentController` with canvas items and turns
user gestures (drag, wire, drop, delete …) into document operations. It never mutates
the graph itself, and it updates only the items affected by each document signal.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass

from PySide6.QtCore import QElapsedTimer, QLineF, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSceneDragDropEvent,
    QGraphicsSceneMouseEvent,
    QInputDialog,
    QMenu,
    QWidget,
)

from orbital.application.document import DocumentController
from orbital.components.base import ComponentDefinition, ComponentRole
from orbital.core.formatting import format_frequency
from orbital.core.issues import Severity
from orbital.engine.results import SimulationResult
from orbital.gui.canvas.analysis import CanvasAnalysis, NodeAnalysis, WireAnalysis, analyse
from orbital.gui.canvas.connections import ConnectionItem, WirePreviewItem
from orbital.gui.canvas.layout import SPACING, auto_layout
from orbital.gui.canvas.nodes import GhostItem, NodeItem, node_size
from orbital.gui.canvas.ports import PortItem
from orbital.gui.canvas.style import ANIMATION_INTERVAL_MS, NODE_WIDTH, CanvasOptions
from orbital.gui.theme import icons
from orbital.gui.theme.tokens import COLORS, qcolor
from orbital.topology.connection import PortRef
from orbital.topology.graph import ConnectionCheck

log = logging.getLogger(__name__)

COMPONENT_MIME = "application/x-orbital-component"
PORT_SNAP_RADIUS = 18.0
SCENE_EXTENT = 20000.0
Position = tuple[float, float]


@dataclass(slots=True)
class _WireDrag:
    anchor: PortItem
    from_output: bool
    rerouting: str | None
    candidates: dict[PortItem, ConnectionCheck]
    hovered: PortItem | None = None


def is_insertable(definition: ComponentDefinition) -> bool:
    """Two-port signal stages can be dropped onto an existing wire."""
    return (
        definition.role is ComponentRole.STAGE
        and definition.signal_input is not None
        and definition.signal_output is not None
    )


class TopologyScene(QGraphicsScene):
    node_double_clicked = Signal(str)
    notice = Signal(str, int)
    """User-facing message and :class:`Severity` value (shown as a canvas toast)."""
    spectrum_point_requested = Signal(str)
    fit_requested = Signal()
    rebuilt = Signal()
    analysis_changed = Signal(object)
    """The :class:`CanvasAnalysis` derived from the latest simulation result."""

    def __init__(self, document: DocumentController, options: CanvasOptions, parent=None) -> None:
        super().__init__(parent)
        self.document = document
        self.registry = document.registry
        self.options = options
        self.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        self.setSceneRect(-SCENE_EXTENT / 2, -SCENE_EXTENT / 2, SCENE_EXTENT, SCENE_EXTENT)

        self._nodes: dict[str, NodeItem] = {}
        self._wires: dict[str, ConnectionItem] = {}
        self._node_wires: dict[str, set[str]] = defaultdict(set)
        self._analysis = CanvasAnalysis()
        self._has_result = False
        self._resetting = False

        self._preview = WirePreviewItem()
        self.addItem(self._preview)
        self._drag: _WireDrag | None = None
        self._move_origin: dict[str, QPointF] | None = None
        self._dragging_nodes = False
        self._guides: list[QLineF] = []
        self._ghost: GhostItem | None = None
        self._insert_target: ConnectionItem | None = None
        self._hovered_node: str | None = None

        self._flow_paused = False
        self._flow_clock = QElapsedTimer()
        self._flow_timer = QTimer(self)
        self._flow_timer.setInterval(ANIMATION_INTERVAL_MS)
        self._flow_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._flow_timer.timeout.connect(self._advance_flow)

        document.node_added.connect(self._on_node_added)
        document.node_removed.connect(self._on_node_removed)
        document.node_changed.connect(self._on_node_changed)
        document.node_moved.connect(self._on_node_moved)
        document.connection_added.connect(self._on_connection_added)
        document.connection_removed.connect(self._on_connection_removed)
        document.document_reset.connect(self.rebuild)
        self.rebuild()

    # ================================================================= queries

    @property
    def is_dragging_nodes(self) -> bool:
        return self._dragging_nodes

    @property
    def analysis(self) -> CanvasAnalysis:
        return self._analysis

    def node_item(self, node_id: str) -> NodeItem | None:
        return self._nodes.get(node_id)

    def node_items(self) -> list[NodeItem]:
        return list(self._nodes.values())

    def wire_item(self, connection_id: str) -> ConnectionItem | None:
        return self._wires.get(connection_id)

    def selected_node_ids(self) -> list[str]:
        return [item.node_id for item in self.selectedItems() if isinstance(item, NodeItem)]

    def selected_connection_ids(self) -> list[str]:
        return [item.connection_id for item in self.selectedItems() if isinstance(item, ConnectionItem)]

    def content_rect(self) -> QRectF:
        rect = QRectF()
        for item in self._nodes.values():
            rect = rect.united(item.sceneBoundingRect())
        return rect

    def _view_widget(self) -> QWidget | None:
        views = self.views()
        return views[0] if views else None

    # ============================================================ synchronisation

    def rebuild(self) -> None:
        """Recreate every item from the document (file load / reset only)."""
        self.cancel_interaction()
        self._resetting = True
        for wire in list(self._wires.values()):
            self.removeItem(wire)
        for node in list(self._nodes.values()):
            self.removeItem(node)
        self._wires.clear()
        self._nodes.clear()
        self._node_wires.clear()
        self._analysis = CanvasAnalysis()
        self._has_result = False
        graph = self.document.graph
        for node in graph.nodes:
            self._on_node_added(node.id)
        for connection in graph.connections:
            self._on_connection_added(connection.id)
        self._resetting = False
        self._update_flow_timer()
        self.rebuilt.emit()

    def _on_node_added(self, node_id: str) -> None:
        node = self.document.graph.node(node_id)
        item = NodeItem(node, self.registry.get(node.type_id), self.options)
        self._nodes[node_id] = item
        self.addItem(item)
        if not self._resetting:
            item.animate_in()
            if self._has_result:
                item.set_analysis(NodeAnalysis(), has_result=False)

    def _on_node_removed(self, node_id: str) -> None:
        item = self._nodes.pop(node_id, None)
        self._node_wires.pop(node_id, None)
        if item is not None:
            self.removeItem(item)
            item.deleteLater()
        if self._hovered_node == node_id:
            self._hovered_node = None

    def _on_node_changed(self, node_id: str) -> None:
        item = self._nodes.get(node_id)
        if item is None:
            return
        item.refresh(self.document.graph.node(node_id))
        for connection_id in self._node_wires.get(node_id, ()):
            wire = self._wires.get(connection_id)
            if wire is not None:
                wire.refresh_labels()

    def _on_node_moved(self, node_id: str) -> None:
        item = self._nodes.get(node_id)
        if item is not None:
            x, y = self.document.graph.node(node_id).position
            item.glide_to(QPointF(x, y), animate=not self._resetting)

    def _on_connection_added(self, connection_id: str) -> None:
        connection = self.document.graph.connection(connection_id)
        source = self._nodes[connection.source.node_id].ports[connection.source.port]
        target = self._nodes[connection.target.node_id].ports[connection.target.port]
        wire = ConnectionItem(connection, source, target)
        self._wires[connection_id] = wire
        self._node_wires[connection.source.node_id].add(connection_id)
        self._node_wires[connection.target.node_id].add(connection_id)
        self.addItem(wire)
        source.set_connected(True)
        target.set_connected(True)

    def _on_connection_removed(self, connection_id: str) -> None:
        wire = self._wires.pop(connection_id, None)
        if wire is None:
            return
        for node_id in (wire.connection.source.node_id, wire.connection.target.node_id):
            self._node_wires.get(node_id, set()).discard(connection_id)
        if self._insert_target is wire:
            self._insert_target = None
        self.removeItem(wire)
        wire.deleteLater()
        graph = self.document.graph
        for port, ref in ((wire.source_port, wire.connection.source), (wire.target_port, wire.connection.target)):
            if graph.has_node(ref.node_id):
                still = any(c.source == ref or c.target == ref for c in graph.connections_of(ref.node_id))
                port.set_connected(still)
        self._update_flow_timer()

    def node_geometry_changed(self, item: NodeItem) -> None:
        for connection_id in self._node_wires.get(item.node_id, ()):
            wire = self._wires.get(connection_id)
            if wire is not None:
                wire.update_path()
        if self._dragging_nodes and item is self.mouseGrabberItem():
            self._compute_guides(item)

    # ================================================================== results

    def apply_result(self, result: SimulationResult) -> None:
        analysis = analyse(result, self.document.graph)
        self._analysis = analysis
        self._has_result = True
        for node_id, item in self._nodes.items():
            item.set_analysis(analysis.nodes.get(node_id, NodeAnalysis()), has_result=True)
        for connection_id, wire in self._wires.items():
            wire.set_analysis(analysis.wires.get(connection_id, WireAnalysis()))
        self._update_flow_timer()
        self.analysis_changed.emit(analysis)

    def set_options(self, options: CanvasOptions) -> None:
        self.options = options
        for item in self._nodes.values():
            item._options = options  # noqa: SLF001 - shared options object
            item.options_changed()
        self._update_flow_timer()
        for wire in self._wires.values():
            wire.update()

    # ============================================================ flow animation

    def set_flow_paused(self, paused: bool) -> None:
        self._flow_paused = paused
        self._update_flow_timer()

    def _update_flow_timer(self) -> None:
        should_run = (
            self.options.animate_flow
            and not self._flow_paused
            and any(wire.is_animated for wire in self._wires.values())
        )
        if should_run and not self._flow_timer.isActive():
            if not self._flow_clock.isValid():
                self._flow_clock.start()
            self._flow_timer.start()
        elif not should_run and self._flow_timer.isActive():
            self._flow_timer.stop()
        for wire in self._wires.values():
            wire.set_flow_enabled(self.options.animate_flow)

    def _advance_flow(self) -> None:
        seconds = self._flow_clock.elapsed() / 1000.0
        for wire in self._wires.values():
            if wire.is_animated:
                wire.set_phase(seconds)

    # ================================================================= hovering

    def set_hovered_node(self, node_id: str | None) -> None:
        if node_id == self._hovered_node:
            return
        for previous in self._node_wires.get(self._hovered_node or "", ()):
            if previous in self._wires:
                self._wires[previous].set_emphasis(False)
        self._hovered_node = node_id
        for connection_id in self._node_wires.get(node_id or "", ()):
            if connection_id in self._wires:
                self._wires[connection_id].set_emphasis(True)

    # ============================================================ node dragging

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and isinstance(self.mouseGrabberItem(), NodeItem):
            self._dragging_nodes = True
            self._move_origin = {
                item.node_id: item.pos() for item in self.selectedItems() if isinstance(item, NodeItem)
            }

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or self._move_origin is None:
            return
        moves: dict[str, tuple[Position, Position]] = {}
        for node_id, origin in self._move_origin.items():
            item = self._nodes.get(node_id)
            if item is not None and (item.pos() - origin).manhattanLength() > 0.01:
                moves[node_id] = ((origin.x(), origin.y()), (item.x(), item.y()))
        self._move_origin = None
        self._dragging_nodes = False
        self._set_guides([])
        if moves:
            self.document.move_nodes(moves)

    def _compute_guides(self, item: NodeItem) -> None:
        rect = item.scene_body_rect()
        guides: list[QLineF] = []
        dragged = set(self.selected_node_ids())
        for other in self._nodes.values():
            if other.node_id in dragged:
                continue
            other_rect = other.scene_body_rect()
            if abs(other_rect.center().y() - rect.center().y()) < 0.5:
                left = min(rect.left(), other_rect.left()) - 24
                right = max(rect.right(), other_rect.right()) + 24
                guides.append(QLineF(left, rect.center().y(), right, rect.center().y()))
            if abs(other_rect.center().x() - rect.center().x()) < 0.5:
                top = min(rect.top(), other_rect.top()) - 24
                bottom = max(rect.bottom(), other_rect.bottom()) + 24
                guides.append(QLineF(rect.center().x(), top, rect.center().x(), bottom))
        self._set_guides(guides)

    def _set_guides(self, guides: list[QLineF]) -> None:
        dirty = QRectF()
        for line in [*self._guides, *guides]:
            dirty = dirty.united(QRectF(line.p1(), line.p2()).normalized().adjusted(-3, -3, 3, 3))
        self._guides = guides
        if not dirty.isNull():
            self.update(dirty)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802
        if not self._guides:
            return
        pen = QPen(qcolor(COLORS.cyan, 0.5), 1.0)
        pen.setCosmetic(True)
        pen.setDashPattern([4.0, 4.0])
        painter.setPen(pen)
        for line in self._guides:
            painter.drawLine(line)

    # ============================================================= wire dragging

    def begin_wire(self, port: PortItem, scene_pos: QPointF) -> None:
        graph = self.document.graph
        anchor = port
        rerouting: str | None = None
        if port.spec.is_input:
            driver = graph.driver_of(PortRef(port.node_id, port.spec.name))
            if driver is not None:
                rerouting = driver.id
                anchor = self._nodes[driver.source.node_id].ports[driver.source.port]
                self._wires[driver.id].hide()
        from_output = anchor.spec.is_output
        anchor_ref = PortRef(anchor.node_id, anchor.spec.name)
        checker = self.document.connection_checker(ignoring=rerouting)
        candidates: dict[PortItem, ConnectionCheck] = {}
        for item in self._nodes.values():
            for candidate in item.ports.values():
                if candidate.spec.is_output == from_output:
                    continue
                ref = PortRef(candidate.node_id, candidate.spec.name)
                check = checker(anchor_ref, ref) if from_output else checker(ref, anchor_ref)
                candidates[candidate] = check
                candidate.set_highlight("ok" if check else "bad")
        self._drag = _WireDrag(anchor, from_output, rerouting, candidates)
        self._preview.set_kind(anchor.spec.kind)
        self._preview.set_validity(WirePreviewItem.NEUTRAL)
        self._preview.show()
        self.update_wire(scene_pos)

    def update_wire(self, scene_pos: QPointF) -> None:
        drag = self._drag
        if drag is None:
            return
        target = self._port_at(scene_pos)
        drag.hovered = target
        anchor = drag.anchor
        if target is not None:
            end, end_dir = target.anchor(), target.direction()
            check = drag.candidates[target]
            if check:
                source, sink = (anchor, target) if drag.from_output else (target, anchor)
                message = f"{source.node_item.label} → {sink.node_item.label}"
                self._preview.set_validity(WirePreviewItem.VALID, message)
            else:
                self._preview.set_validity(WirePreviewItem.INVALID, check.reason)
        else:
            end = scene_pos
            end_dir = QPointF(-1.0, 0.0) if drag.from_output else QPointF(1.0, 0.0)
            hint = "Release to disconnect" if drag.rerouting else ""
            self._preview.set_validity(WirePreviewItem.NEUTRAL, hint)
        if drag.from_output:
            self._preview.set_geometry(anchor.anchor(), anchor.direction(), end, end_dir)
        else:
            self._preview.set_geometry(end, end_dir if target is None else target.direction(),
                                       anchor.anchor(), anchor.direction())

    def end_wire(self, scene_pos: QPointF) -> None:
        drag = self._drag
        if drag is None:
            return
        target = self._port_at(scene_pos)
        self._finish_wire_drag()
        if target is not None:
            check = drag.candidates[target]
            if not check:
                self.notice.emit(f"Connection rejected: {check.reason}", int(Severity.WARNING))
                log.warning("Connection rejected: %s", check.reason)
                return
            anchor_ref = PortRef(drag.anchor.node_id, drag.anchor.spec.name)
            target_ref = PortRef(target.node_id, target.spec.name)
            source, sink = (anchor_ref, target_ref) if drag.from_output else (target_ref, anchor_ref)
            if drag.rerouting is not None:
                self.document.reroute(drag.rerouting, source, sink)
            else:
                self.document.connect(source, sink)
        elif drag.rerouting is not None:
            self.document.remove_items([], [drag.rerouting])
            self.notice.emit("Connection removed", int(Severity.INFO))

    def _finish_wire_drag(self) -> None:
        drag = self._drag
        self._drag = None
        self._preview.hide()
        if drag is None:
            return
        for port in drag.candidates:
            port.set_highlight(None)
        if drag.rerouting is not None and drag.rerouting in self._wires:
            self._wires[drag.rerouting].show()

    def cancel_interaction(self) -> bool:
        """Abort an in-progress wire drag or drop preview. Returns ``True`` if one was active."""
        active = self._drag is not None or self._ghost is not None
        if self._drag is not None:
            grabber = self.mouseGrabberItem()
            self._finish_wire_drag()
            if grabber is not None:
                grabber.ungrabMouse()
        self._clear_ghost()
        return active

    def _port_at(self, scene_pos: QPointF) -> PortItem | None:
        drag = self._drag
        if drag is None:
            return None
        best: PortItem | None = None
        best_distance = PORT_SNAP_RADIUS
        for port in drag.candidates:
            distance = QLineF(port.anchor(), scene_pos).length()
            if distance < best_distance:
                best, best_distance = port, distance
        if best is not None:
            return best
        # Dropping on a node body picks its best matching port.
        for item in self.items(scene_pos):
            if isinstance(item, NodeItem) and item is not drag.anchor.node_item:
                options = [p for p in item.ports.values() if p in drag.candidates]
                same_kind = [p for p in options if p.spec.kind is drag.anchor.spec.kind]
                valid = [p for p in same_kind if drag.candidates[p]]
                return (valid or same_kind or [None])[0]
        return None

    # ============================================================ drag and drop

    @staticmethod
    def _mime_type_id(event: QGraphicsSceneDragDropEvent) -> str | None:
        mime = event.mimeData()
        if mime is None or not mime.hasFormat(COMPONENT_MIME):
            return None
        return bytes(mime.data(COMPONENT_MIME).data()).decode("utf-8")

    def dragEnterEvent(self, event: QGraphicsSceneDragDropEvent) -> None:  # noqa: N802
        type_id = self._mime_type_id(event)
        if type_id is None or type_id not in self.registry:
            event.ignore()
            return
        self._clear_ghost()
        self._ghost = GhostItem(self.registry.get(type_id))
        self.addItem(self._ghost)
        self._update_ghost(event.scenePos())
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragMoveEvent(self, event: QGraphicsSceneDragDropEvent) -> None:  # noqa: N802
        if self._ghost is None:
            event.ignore()
            return
        self._update_ghost(event.scenePos())
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragLeaveEvent(self, event: QGraphicsSceneDragDropEvent) -> None:  # noqa: N802
        self._clear_ghost()
        event.accept()

    def dropEvent(self, event: QGraphicsSceneDragDropEvent) -> None:  # noqa: N802
        ghost = self._ghost
        if ghost is None:
            event.ignore()
            return
        type_id = ghost.definition.type_id
        position = (ghost.x(), ghost.y())
        target = self._insert_target
        self._clear_ghost()
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if target is not None:
            node_id = self.insert_on_connection(type_id, target.connection_id)
        else:
            node_id = self.document.add_component(type_id, self._free_position(position, type_id))
        if node_id:
            self.select_nodes([node_id])

    def _update_ghost(self, scene_pos: QPointF) -> None:
        ghost = self._ghost
        if ghost is None:
            return
        x, y = self.options.snap(scene_pos.x() - ghost.width / 2, scene_pos.y() - ghost.height / 2)
        ghost.setPos(x, y)
        target: ConnectionItem | None = None
        if is_insertable(ghost.definition):
            probe = QRectF(scene_pos.x() - 10, scene_pos.y() - 10, 20, 20)
            for item in self.items(probe):
                if isinstance(item, ConnectionItem) and item.is_signal and item.isVisible():
                    target = item
                    break
        if target is not self._insert_target:
            if self._insert_target is not None:
                self._insert_target.set_insert_target(False)
            if target is not None:
                target.set_insert_target(True)
            self._insert_target = target
        ghost.setOpacity(0.55 if target is not None else 0.9)

    def _clear_ghost(self) -> None:
        if self._insert_target is not None:
            self._insert_target.set_insert_target(False)
            self._insert_target = None
        if self._ghost is not None:
            self.removeItem(self._ghost)
            self._ghost = None

    # =========================================================== edit operations

    def add_component(self, type_id: str, scene_pos: QPointF | None = None) -> str:
        """Add a component centred on ``scene_pos`` (default: the visible centre)."""
        definition = self.registry.get(type_id)
        width, height = node_size(definition)
        if scene_pos is None:
            view = self._view_widget()
            scene_pos = view.mapToScene(view.viewport().rect().center()) if view is not None else QPointF()
        x, y = self.options.snap(scene_pos.x() - width / 2, scene_pos.y() - height / 2)
        node_id = self.document.add_component(type_id, self._free_position((x, y), type_id))
        self.select_nodes([node_id])
        return node_id

    def _free_position(self, position: Position, type_id: str) -> Position:
        width, height = node_size(self.registry.get(type_id))
        x, y = position
        for attempt in range(60):
            candidate = QRectF(x, y, width, height).adjusted(-16, -16, 16, 16)
            if not any(item.scene_body_rect().intersects(candidate) for item in self._nodes.values()):
                return x, y
            x += SPACING
            if attempt % 6 == 5:
                x = position[0]
                y += 140.0
        return position

    def insert_on_connection(self, type_id: str, connection_id: str) -> str | None:
        definition = self.registry.get(type_id)
        if not is_insertable(definition) or not self.document.graph.has_connection(connection_id):
            return None
        position, moves = self._insertion_plan(connection_id)
        frequency = self._analysis.connection_frequency.get(connection_id)
        node_id = self.document.insert_into_connection(
            type_id, connection_id, position, tune_frequency_hz=frequency, make_room=moves
        )
        if node_id is None:
            self.notice.emit(f"{definition.display_name} cannot be inserted here", int(Severity.WARNING))
        elif frequency is not None and definition.tune(definition.default_params(), frequency) is not None:
            self.notice.emit(f"{definition.display_name} inserted and tuned to {format_frequency(frequency)}",
                             int(Severity.INFO))
        return node_id

    def _insertion_plan(self, connection_id: str) -> tuple[Position, dict[str, tuple[Position, Position]]]:
        graph = self.document.graph
        connection = graph.connection(connection_id)
        source = graph.node(connection.source.node_id)
        target = graph.node(connection.target.node_id)
        source_width, _ = node_size(self.registry.get(source.type_id))
        (sx, sy), (tx, ty) = source.position, target.position
        gap = tx - (sx + source_width)
        if tx <= sx:  # backwards wire: no sensible shift direction
            mid = self.options.snap((sx + tx) / 2, (sy + ty) / 2 + 140)
            return mid, {}
        if gap >= NODE_WIDTH + 40 and abs(sy - ty) < 1:
            return self.options.snap(sx + source_width + (gap - NODE_WIDTH) / 2, sy), {}
        moves: dict[str, tuple[Position, Position]] = {}
        for node in graph.nodes:
            nx, ny = node.position
            if node.id != source.id and nx >= tx - 1 and abs(ny - ty) <= 280:
                moves[node.id] = ((nx, ny), (nx + SPACING, ny))
        return (tx, ty), moves

    def delete_selection(self) -> None:
        nodes = self.selected_node_ids()
        wires = [w for w in self.selected_connection_ids()
                 if not any(self.document.graph.connection(w).touches(n) for n in nodes)]
        if nodes or wires:
            self.document.remove_items(nodes, wires)

    def duplicate_selection(self) -> None:
        nodes = self.selected_node_ids()
        if nodes:
            copies = self.document.duplicate(nodes, offset=(40.0, 140.0))
            self.select_nodes(copies)

    def select_nodes(self, node_ids: list[str]) -> None:
        self.clearSelection()
        for node_id in node_ids:
            item = self._nodes.get(node_id)
            if item is not None:
                item.setSelected(True)
        view = self._view_widget()
        if view is not None and node_ids:
            view.setFocus()

    def select_all(self) -> None:
        for item in [*self._nodes.values(), *self._wires.values()]:
            item.setSelected(True)

    def nudge(self, dx: float, dy: float) -> None:
        graph = self.document.graph
        moves = {}
        for node_id in self.selected_node_ids():
            x, y = graph.node(node_id).position
            moves[node_id] = ((x, y), (x + dx, y + dy))
        if moves:
            self.document.move_nodes(moves, "Nudge")

    def arrange(self) -> None:
        graph = self.document.graph
        positions = auto_layout(graph)
        moves = {node_id: (graph.node(node_id).position, position) for node_id, position in positions.items()}
        self.document.move_nodes(moves, "Auto-arrange")
        QTimer.singleShot(300, self.fit_requested.emit)

    def rename(self, node_id: str) -> None:
        graph = self.document.graph
        if not graph.has_node(node_id):
            return
        node = graph.node(node_id)
        text, ok = QInputDialog.getText(self._view_widget(), "Rename Component", "Label", text=node.label)
        if ok and text.strip():
            self.document.rename_node(node_id, text)

    # ============================================================ context menus

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:  # noqa: N802
        if self.cancel_interaction():
            return
        item = self._interactive_item_at(event.scenePos())
        menu = QMenu(self._view_widget())
        if isinstance(item, NodeItem):
            if not item.isSelected():
                self.clearSelection()
                item.setSelected(True)
            self._fill_node_menu(menu, item)
        elif isinstance(item, ConnectionItem):
            self.clearSelection()
            item.setSelected(True)
            self._fill_wire_menu(menu, item)
        else:
            self._fill_canvas_menu(menu, event.scenePos())
        menu.exec(event.screenPos())
        event.accept()

    def _interactive_item_at(self, scene_pos: QPointF) -> QGraphicsItem | None:
        for item in self.items(scene_pos):
            current: QGraphicsItem | None = item
            while current is not None:
                if isinstance(current, (NodeItem, ConnectionItem)):
                    return current
                current = current.parentItem()
        return None

    @staticmethod
    def _shortcut(action, sequence: str) -> None:
        action.setShortcut(QKeySequence(sequence))
        action.setShortcutVisibleInContextMenu(True)

    def _fill_node_menu(self, menu: QMenu, item: NodeItem) -> None:
        node_id = item.node_id
        graph = self.document.graph
        definition = item.definition
        analysis = item.analysis
        menu.addAction(icons.icon("pencil"), "Rename…", lambda: self.rename(node_id))
        self._shortcut(menu.addAction(icons.icon("duplicate"), "Duplicate", self.duplicate_selection), "Ctrl+D")
        if analysis.in_path and definition.role in (ComponentRole.SOURCE, ComponentRole.STAGE):
            menu.addAction(icons.icon("target"), "Show in Spectrum Analyzer",
                           lambda: self.spectrum_point_requested.emit(node_id))
        frequency = analysis.input_frequency_hz
        if frequency is not None and graph.has_node(node_id):
            tuned = definition.tune(graph.node(node_id).params, frequency)
            if tuned is not None and tuned != graph.node(node_id).params:
                menu.addAction(icons.icon("wave"), f"Tune to Carrier ({format_frequency(frequency)})",
                               lambda: self.document.tune_to_frequency(node_id, frequency))
        menu.addSeparator()
        disconnect = menu.addAction(icons.icon("unlink"), "Disconnect", lambda: self.document.disconnect_node(node_id))
        disconnect.setEnabled(bool(graph.connections_of(node_id)))
        count = len(self.selected_node_ids())
        delete = menu.addAction(icons.icon("trash", COLORS.red, active_color=COLORS.red),
                                "Delete" if count <= 1 else f"Delete {count} Components", self.delete_selection)
        self._shortcut(delete, "Del")

    def _fill_wire_menu(self, menu: QMenu, wire: ConnectionItem) -> None:
        connection_id = wire.connection_id
        if wire.is_signal:
            insert = menu.addMenu(icons.icon("plus"), "Insert Component")
            for definition in self.registry:
                if is_insertable(definition):
                    insert.addAction(
                        definition.display_name,
                        lambda type_id=definition.type_id: self._insert_and_select(type_id, connection_id),
                    )
            menu.addSeparator()
        delete = menu.addAction(icons.icon("trash", COLORS.red, active_color=COLORS.red), "Delete Connection",
                                lambda: self.document.remove_items([], [connection_id]))
        self._shortcut(delete, "Del")

    def _insert_and_select(self, type_id: str, connection_id: str) -> None:
        node_id = self.insert_on_connection(type_id, connection_id)
        if node_id:
            self.select_nodes([node_id])

    def _fill_canvas_menu(self, menu: QMenu, scene_pos: QPointF) -> None:
        add = menu.addMenu(icons.icon("plus"), "Add Component")
        for category, definitions in self.registry.by_category().items():
            if not definitions:
                continue
            submenu = add.addMenu(category.value)
            for definition in definitions:
                submenu.addAction(
                    definition.display_name,
                    lambda type_id=definition.type_id: self.add_component(type_id, scene_pos),
                )
        menu.addSeparator()
        self._shortcut(menu.addAction(icons.icon("select"), "Select All", self.select_all), "Ctrl+A")
        menu.addAction(icons.icon("arrange"), "Auto-Arrange", self.arrange).setEnabled(bool(self._nodes))
        self._shortcut(menu.addAction(icons.icon("fit"), "Fit to View", self.fit_requested.emit), "F")
