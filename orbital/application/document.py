"""The open receiver document: graph + undo stack + change notifications.

``DocumentController`` is the *only* object that mutates the topology graph while the
GUI runs. User operations are pushed as undo commands; commands call the primitive
``_insert_* / _delete_* / _apply_*`` methods, which mutate the graph and emit
fine-grained Qt signals. Views (canvas, inspector, …) listen to those signals and
update just the affected items — the scene is never rebuilt for a parameter change.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoStack

from orbital.application.commands import (
    AddConnectionCommand,
    AddNodeCommand,
    MoveNodesCommand,
    RemoveConnectionCommand,
    RemoveItemsCommand,
    RenameNodeCommand,
    SetDocumentInfoCommand,
    SetParamsCommand,
)
from orbital.components.base import ComponentRole, PortKind
from orbital.components.params import ComponentParams
from orbital.components.registry import ComponentRegistry
from orbital.core.errors import TopologyError
from orbital.topology import serialization
from orbital.topology.connection import Connection, PortRef
from orbital.topology.graph import ConnectionCheck, Node, TopologyGraph

log = logging.getLogger(__name__)

Position = tuple[float, float]


class DocumentController(QObject):
    node_added = Signal(str)
    node_removed = Signal(str)
    node_changed = Signal(str)
    node_moved = Signal(str)
    connection_added = Signal(str)
    connection_removed = Signal(str)
    document_reset = Signal()
    changed = Signal()
    """Any change that affects simulation results."""
    metadata_changed = Signal()
    """Title, description, file path or dirty state changed."""

    def __init__(self, registry: ComponentRegistry, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.registry = registry
        self._graph = TopologyGraph(registry, name="Untitled Receiver")
        self._path: Path | None = None
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(500)
        self.undo_stack.cleanChanged.connect(lambda _clean: self.metadata_changed.emit())

    # ------------------------------------------------------------------ state

    @property
    def graph(self) -> TopologyGraph:
        """The live graph. Read freely; never mutate it directly."""
        return self._graph

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def title(self) -> str:
        return self._graph.name

    @property
    def is_dirty(self) -> bool:
        return not self.undo_stack.isClean()

    # ------------------------------------------------- primitive mutations (commands)

    def _insert_node(self, node: Node) -> None:
        self._graph.add_node(node)
        self.node_added.emit(node.id)
        self.changed.emit()

    def _delete_node(self, node_id: str) -> None:
        connections = self._graph.connections_of(node_id)
        for connection in connections:
            self._graph.remove_connection(connection.id)
            self.connection_removed.emit(connection.id)
        self._graph.remove_node(node_id)
        self.node_removed.emit(node_id)
        self.changed.emit()

    def _insert_connection(self, connection: Connection) -> None:
        self._graph.add_connection(connection)
        self.connection_added.emit(connection.id)
        self.changed.emit()

    def _delete_connection(self, connection_id: str) -> None:
        if not self._graph.has_connection(connection_id):
            return
        self._graph.remove_connection(connection_id)
        self.connection_removed.emit(connection_id)
        self.changed.emit()

    def _apply_params(self, node_id: str, params: ComponentParams) -> None:
        self._graph.set_params(node_id, params)
        self.node_changed.emit(node_id)
        self.changed.emit()

    def _apply_label(self, node_id: str, label: str) -> None:
        self._graph.set_label(node_id, label)
        self.node_changed.emit(node_id)
        self.changed.emit()

    def _apply_positions(self, positions: dict[str, Position]) -> None:
        for node_id, position in positions.items():
            if self._graph.has_node(node_id):
                self._graph.set_position(node_id, position)
                self.node_moved.emit(node_id)

    def _apply_info(self, name: str, description: str) -> None:
        self._graph.name = name
        self._graph.description = description
        self.metadata_changed.emit()

    # --------------------------------------------------------- user operations

    def add_component(self, type_id: str, position: Position, params: ComponentParams | None = None) -> str:
        definition = self.registry.get(type_id)
        node = Node(
            id=self._graph.new_node_id(definition.label_prefix),
            type_id=type_id,
            label=self._graph.new_label(definition.label_prefix),
            params=params or definition.default_params(),
            position=position,
        )
        self.undo_stack.push(AddNodeCommand(self, node, f"Add {definition.display_name}"))
        return node.id

    def remove_items(self, node_ids: list[str], connection_ids: list[str]) -> None:
        command = RemoveItemsCommand(self, node_ids, connection_ids, self._removal_text(node_ids, connection_ids))
        if not command.is_empty:
            self.undo_stack.push(command)

    def _removal_text(self, node_ids: list[str], connection_ids: list[str]) -> str:
        if len(node_ids) == 1 and not connection_ids:
            return f"Delete {self._graph.node(node_ids[0]).label}"
        if node_ids:
            return f"Delete {len(node_ids)} components"
        return "Delete connection" if len(connection_ids) == 1 else f"Delete {len(connection_ids)} connections"

    def move_nodes(self, moves: dict[str, tuple[Position, Position]], text: str = "Move") -> None:
        moves = {k: v for k, v in moves.items() if v[0] != v[1] and self._graph.has_node(k)}
        if moves:
            label = text if len(moves) > 1 or text != "Move" else f"Move {self._graph.node(next(iter(moves))).label}"
            self.undo_stack.push(MoveNodesCommand(self, moves, label))

    def check_connection(self, source: PortRef, target: PortRef, *, ignoring: str | None = None) -> ConnectionCheck:
        return self.connection_checker(ignoring=ignoring)(source, target)

    def connection_checker(self, *, ignoring: str | None = None) -> Callable[[PortRef, PortRef], ConnectionCheck]:
        """A validator for many candidate connections against one graph state.

        With ``ignoring`` the checks run against a private copy without that connection
        (used while the user drags an existing wire to a new port).
        """
        if ignoring is None or not self._graph.has_connection(ignoring):
            return self._graph.check_connection
        trial = self._graph.copy()
        trial.remove_connection(ignoring)
        return trial.check_connection

    def connect(self, source: PortRef, target: PortRef) -> ConnectionCheck:
        check = self._graph.check_connection(source, target)
        if check:
            connection = Connection(self._graph.new_connection_id(), source, target)
            label = f"Connect {self._graph.node(source.node_id).label} → {self._graph.node(target.node_id).label}"
            self.undo_stack.push(AddConnectionCommand(self, connection, label))
        return check

    def reroute(self, connection_id: str, source: PortRef, target: PortRef) -> ConnectionCheck:
        """Replace an existing connection by a new one in a single undo step."""
        old = self._graph.connection(connection_id)
        if (old.source, old.target) == (source, target):
            return ConnectionCheck(True)
        check = self.check_connection(source, target, ignoring=connection_id)
        if check:
            self.undo_stack.beginMacro("Reconnect")
            self.undo_stack.push(RemoveConnectionCommand(self, old))
            self.undo_stack.push(AddConnectionCommand(self, Connection(self._graph.new_connection_id(), source, target)))
            self.undo_stack.endMacro()
        return check

    def set_parameter(self, node_id: str, name: str, value: Any) -> None:
        """Validate and apply one parameter value (raises ``ParameterError``)."""
        node = self._graph.node(node_id)
        new_params = node.params.with_value(name, value)
        if new_params == node.params:
            return
        label = type(node.params).field(name).label
        self.undo_stack.push(
            SetParamsCommand(self, node_id, node.params, new_params, f"Set {node.label} {label}", merge_key=name)
        )

    def replace_params(self, node_id: str, params: ComponentParams, text: str) -> None:
        node = self._graph.node(node_id)
        if params != node.params:
            self.undo_stack.push(SetParamsCommand(self, node_id, node.params, params, text))

    def tune_to_frequency(self, node_id: str, frequency_hz: float) -> bool:
        node = self._graph.node(node_id)
        tuned = self.registry.get(node.type_id).tune(node.params, frequency_hz)
        if tuned is None or tuned == node.params:
            return False
        self.replace_params(node_id, tuned, f"Tune {node.label}")
        return True

    def rename_node(self, node_id: str, label: str) -> None:
        label = label.strip()
        node = self._graph.node(node_id)
        if not label or label == node.label:
            return
        self.undo_stack.push(RenameNodeCommand(self, node_id, node.label, label))

    def set_document_info(self, name: str, description: str) -> None:
        name = name.strip() or "Untitled Receiver"
        old = (self._graph.name, self._graph.description)
        if (name, description) != old:
            self.undo_stack.push(SetDocumentInfoCommand(self, old, (name, description), "Edit receiver details"))

    def insert_into_connection(
        self,
        type_id: str,
        connection_id: str,
        position: Position,
        tune_frequency_hz: float | None = None,
        make_room: dict[str, tuple[Position, Position]] | None = None,
    ) -> str | None:
        """Splice a two-port component into an existing signal connection.

        ``make_room`` optionally moves other nodes (e.g. shifts the downstream chain)
        within the same undo step.
        """
        definition = self.registry.get(type_id)
        if definition.role is not ComponentRole.STAGE or not (definition.signal_input and definition.signal_output):
            return None
        connection = self._graph.connection(connection_id)
        if self._graph.port_spec(connection.source).kind is not PortKind.SIGNAL:
            return None
        params = definition.default_params()
        if tune_frequency_hz is not None:
            params = definition.tune(params, tune_frequency_hz) or params
        node = Node(
            self._graph.new_node_id(definition.label_prefix),
            type_id,
            self._graph.new_label(definition.label_prefix),
            params,
            position,
        )
        trial = self._graph.copy()
        trial.remove_connection(connection_id)
        trial.add_node(replace(node))
        first = trial.check_connection(connection.source, PortRef(node.id, definition.signal_input.name))
        if not first:
            return None
        trial.connect(connection.source, PortRef(node.id, definition.signal_input.name), "probe-a")
        if not trial.check_connection(PortRef(node.id, definition.signal_output.name), connection.target):
            return None
        self.undo_stack.beginMacro(f"Insert {definition.display_name}")
        moves = {k: v for k, v in (make_room or {}).items() if v[0] != v[1] and self._graph.has_node(k)}
        if moves:
            self.undo_stack.push(MoveNodesCommand(self, moves, "Make room"))
        self.undo_stack.push(RemoveConnectionCommand(self, connection))
        self.undo_stack.push(AddNodeCommand(self, node, f"Add {definition.display_name}"))
        self.undo_stack.push(
            AddConnectionCommand(
                self,
                Connection(self._graph.new_connection_id(), connection.source,
                           PortRef(node.id, definition.signal_input.name)),
            )
        )
        self.undo_stack.push(
            AddConnectionCommand(
                self,
                Connection(self._graph.new_connection_id(), PortRef(node.id, definition.signal_output.name),
                           connection.target),
            )
        )
        self.undo_stack.endMacro()
        return node.id

    def duplicate(self, node_ids: list[str], offset: Position = (48.0, 48.0)) -> list[str]:
        originals = [self._graph.node(n) for n in node_ids if self._graph.has_node(n)]
        if not originals:
            return []
        id_map: dict[str, str] = {}
        self.undo_stack.beginMacro("Duplicate" if len(originals) > 1 else f"Duplicate {originals[0].label}")
        for original in originals:
            definition = self.registry.get(original.type_id)
            copy = Node(
                self._graph.new_node_id(definition.label_prefix),
                original.type_id,
                self._graph.new_label(definition.label_prefix),
                original.params,
                (original.position[0] + offset[0], original.position[1] + offset[1]),
            )
            self.undo_stack.push(AddNodeCommand(self, copy, f"Add {definition.display_name}"))
            id_map[original.id] = copy.id
        for connection in self._graph.connections:
            if connection.source.node_id in id_map and connection.target.node_id in id_map:
                source = PortRef(id_map[connection.source.node_id], connection.source.port)
                target = PortRef(id_map[connection.target.node_id], connection.target.port)
                if self._graph.check_connection(source, target):
                    self.undo_stack.push(
                        AddConnectionCommand(self, Connection(self._graph.new_connection_id(), source, target))
                    )
        self.undo_stack.endMacro()
        return list(id_map.values())

    def disconnect_node(self, node_id: str) -> None:
        connections = [c.id for c in self._graph.connections_of(node_id)]
        if connections:
            self.remove_items([], connections)

    # --------------------------------------------------------------- documents

    def load_graph(self, graph: TopologyGraph, path: Path | None = None) -> None:
        """Replace the whole document (file open, preset, reset). Clears undo history."""
        self._graph.replace_contents(graph)
        self._path = path
        self.undo_stack.clear()
        self.undo_stack.setClean()
        self.document_reset.emit()
        self.changed.emit()
        self.metadata_changed.emit()

    def new_document(self) -> None:
        self.load_graph(TopologyGraph(self.registry, name="Untitled Receiver"))

    def open_file(self, path: Path) -> None:
        """Load a topology file (raises ``SerializationError``)."""
        self.load_graph(serialization.load(path, self.registry), path)
        log.info("Opened %s", path.name)

    def save_file(self, path: Path) -> None:
        """Write the document (raises ``SerializationError``)."""
        serialization.save(self._graph, path)
        self._path = path
        self.undo_stack.setClean()
        self.metadata_changed.emit()
        log.info("Saved %s", path.name)

    def node_label(self, node_id: str) -> str:
        try:
            return self._graph.node(node_id).label
        except TopologyError:
            return node_id
