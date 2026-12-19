"""Undoable commands. Each mutates the document only through its primitive methods."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtGui import QUndoCommand

from orbital.components.params import ComponentParams
from orbital.topology.connection import Connection
from orbital.topology.graph import Node

if TYPE_CHECKING:
    from orbital.application.document import DocumentController

Position = tuple[float, float]


class _DocumentCommand(QUndoCommand):
    def __init__(self, document: DocumentController, text: str) -> None:
        super().__init__(text)
        self._document = document


class AddNodeCommand(_DocumentCommand):
    def __init__(self, document: DocumentController, node: Node, text: str) -> None:
        super().__init__(document, text)
        self._node = replace(node)

    def redo(self) -> None:
        self._document._insert_node(replace(self._node))

    def undo(self) -> None:
        self._document._delete_node(self._node.id)


class RemoveItemsCommand(_DocumentCommand):
    """Remove nodes (with every attached connection) and/or individual connections."""

    def __init__(
        self, document: DocumentController, node_ids: list[str], connection_ids: list[str], text: str
    ) -> None:
        super().__init__(document, text)
        graph = document.graph
        node_set = set(node_ids)
        self._nodes = [replace(node) for node in graph if node.id in node_set]
        self._connections = [
            c
            for c in graph.connections
            if c.id in connection_ids or c.source.node_id in node_set or c.target.node_id in node_set
        ]

    @property
    def is_empty(self) -> bool:
        return not self._nodes and not self._connections

    def redo(self) -> None:
        for connection in self._connections:
            self._document._delete_connection(connection.id)
        for node in self._nodes:
            self._document._delete_node(node.id)

    def undo(self) -> None:
        for node in self._nodes:
            self._document._insert_node(replace(node))
        for connection in self._connections:
            self._document._insert_connection(connection)


class MoveNodesCommand(_DocumentCommand):
    def __init__(self, document: DocumentController, moves: dict[str, tuple[Position, Position]], text: str) -> None:
        super().__init__(document, text)
        self._moves = dict(moves)

    def redo(self) -> None:
        self._document._apply_positions({node_id: new for node_id, (_, new) in self._moves.items()})

    def undo(self) -> None:
        self._document._apply_positions({node_id: old for node_id, (old, _) in self._moves.items()})


class AddConnectionCommand(_DocumentCommand):
    def __init__(self, document: DocumentController, connection: Connection, text: str = "Connect") -> None:
        super().__init__(document, text)
        self._connection = connection

    def redo(self) -> None:
        self._document._insert_connection(self._connection)

    def undo(self) -> None:
        self._document._delete_connection(self._connection.id)


class RemoveConnectionCommand(_DocumentCommand):
    def __init__(self, document: DocumentController, connection: Connection, text: str = "Disconnect") -> None:
        super().__init__(document, text)
        self._connection = connection

    def redo(self) -> None:
        self._document._delete_connection(self._connection.id)

    def undo(self) -> None:
        self._document._insert_connection(self._connection)


class SetParamsCommand(_DocumentCommand):
    """Parameter change; consecutive edits of the same parameter merge (slider drags)."""

    MERGE_ID = 0x0A11
    MERGE_WINDOW_S = 1.2

    def __init__(
        self,
        document: DocumentController,
        node_id: str,
        old: ComponentParams,
        new: ComponentParams,
        text: str,
        merge_key: str | None = None,
    ) -> None:
        super().__init__(document, text)
        self._node_id = node_id
        self._old = old
        self._new = new
        self._merge_key = merge_key
        self._stamp = time.monotonic()

    def id(self) -> int:  # noqa: A003 - Qt API
        return self.MERGE_ID if self._merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:  # noqa: N802 - Qt API
        if not isinstance(other, SetParamsCommand):
            return False
        if (other._node_id, other._merge_key) != (self._node_id, self._merge_key):
            return False
        if other._stamp - self._stamp > self.MERGE_WINDOW_S:
            return False
        self._new = other._new
        self._stamp = other._stamp
        if self._new == self._old:
            self.setObsolete(True)
        return True

    def redo(self) -> None:
        self._document._apply_params(self._node_id, self._new)

    def undo(self) -> None:
        self._document._apply_params(self._node_id, self._old)


class RenameNodeCommand(_DocumentCommand):
    def __init__(self, document: DocumentController, node_id: str, old: str, new: str) -> None:
        super().__init__(document, f"Rename {old} → {new}")
        self._node_id, self._old, self._new = node_id, old, new

    def redo(self) -> None:
        self._document._apply_label(self._node_id, self._new)

    def undo(self) -> None:
        self._document._apply_label(self._node_id, self._old)


class SetDocumentInfoCommand(_DocumentCommand):
    def __init__(
        self, document: DocumentController, old: tuple[str, str], new: tuple[str, str], text: str
    ) -> None:
        super().__init__(document, text)
        self._old, self._new = old, new

    def redo(self) -> None:
        self._document._apply_info(*self._new)

    def undo(self) -> None:
        self._document._apply_info(*self._old)
