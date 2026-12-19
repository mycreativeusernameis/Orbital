"""The receiver topology graph.

Nodes are component instances; edges are directed port-to-port connections. The graph
enforces *connection rules* on every mutation (so an invalid edge can never exist),
while softer, whole-graph rules (unconnected nodes, missing LO, …) are reported by
:mod:`orbital.topology.topology_validator`.

Connection rules
----------------
1. Output port → input port, between two different nodes.
2. Port kinds must match (signal → signal, LO → LO).
3. An input port accepts exactly one driver.
4. A signal output drives at most one *non-tap* input (any number of probe taps).
   An LO output drives at most one LO port.
5. No feedback loops (the graph stays acyclic).

The graph has no Qt dependency. It is mutable; :meth:`TopologyGraph.copy` produces an
independent snapshot (parameter models are immutable and therefore shared).
"""

from __future__ import annotations

import itertools
import re
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Protocol

from orbital.components.base import PortKind, PortSpec
from orbital.components.params import ComponentParams
from orbital.core.errors import ConnectionRejected, TopologyError
from orbital.topology.connection import Connection, PortRef


class PortResolver(Protocol):
    """Anything that can tell the ports of a component type (the registry)."""

    def ports_of(self, type_id: str) -> tuple[PortSpec, ...]: ...


@dataclass(slots=True)
class Node:
    """A component instance placed in the receiver."""

    id: str
    type_id: str
    label: str
    params: ComponentParams
    position: tuple[float, float] = (0.0, 0.0)


@dataclass(frozen=True, slots=True)
class ConnectionCheck:
    ok: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.ok


_ACCEPT = ConnectionCheck(True)


class TopologyGraph:
    """Directed graph of :class:`Node` objects joined by :class:`Connection` edges."""

    def __init__(self, resolver: PortResolver, *, name: str = "Untitled Receiver", description: str = "") -> None:
        self._resolver = resolver
        self._nodes: dict[str, Node] = {}
        self._connections: dict[str, Connection] = {}
        self.name = name
        self.description = description

    # ------------------------------------------------------------------ queries

    @property
    def resolver(self) -> PortResolver:
        return self._resolver

    @property
    def nodes(self) -> list[Node]:
        return list(self._nodes.values())

    @property
    def connections(self) -> list[Connection]:
        return list(self._connections.values())

    def node(self, node_id: str) -> Node:
        try:
            return self._nodes[node_id]
        except KeyError:
            raise TopologyError(f"No node with id '{node_id}'") from None

    def connection(self, connection_id: str) -> Connection:
        try:
            return self._connections[connection_id]
        except KeyError:
            raise TopologyError(f"No connection with id '{connection_id}'") from None

    def has_node(self, node_id: str) -> bool:
        return node_id in self._nodes

    def has_connection(self, connection_id: str) -> bool:
        return connection_id in self._connections

    def __len__(self) -> int:
        return len(self._nodes)

    def __iter__(self) -> Iterator[Node]:
        return iter(list(self._nodes.values()))

    def ports_of(self, node_id: str) -> tuple[PortSpec, ...]:
        return self._resolver.ports_of(self.node(node_id).type_id)

    def port_spec(self, ref: PortRef) -> PortSpec:
        for spec in self.ports_of(ref.node_id):
            if spec.name == ref.port:
                return spec
        raise TopologyError(f"Node '{ref.node_id}' has no port '{ref.port}'")

    def connections_of(self, node_id: str) -> list[Connection]:
        return [c for c in self._connections.values() if c.touches(node_id)]

    def connections_from(self, node_id: str, port: str | None = None) -> list[Connection]:
        return [
            c
            for c in self._connections.values()
            if c.source.node_id == node_id and (port is None or c.source.port == port)
        ]

    def connections_to(self, node_id: str, port: str | None = None) -> list[Connection]:
        return [
            c
            for c in self._connections.values()
            if c.target.node_id == node_id and (port is None or c.target.port == port)
        ]

    def driver_of(self, ref: PortRef) -> Connection | None:
        """The connection feeding an input port, if any."""
        return next((c for c in self._connections.values() if c.target == ref), None)

    def is_tap(self, ref: PortRef) -> bool:
        return self.port_spec(ref).tap

    def downstream_connection(self, node_id: str, port: str) -> Connection | None:
        """The (single) connection from an output port into a non-tap input."""
        for connection in self.connections_from(node_id, port):
            if not self.is_tap(connection.target):
                return connection
        return None

    def successors(self, node_id: str) -> list[str]:
        return [c.target.node_id for c in self.connections_from(node_id)]

    # ----------------------------------------------------------------- mutation

    def add_node(self, node: Node) -> Node:
        if node.id in self._nodes:
            raise TopologyError(f"Duplicate node id '{node.id}'")
        self._resolver.ports_of(node.type_id)  # raises for unknown component types
        self._nodes[node.id] = node
        return node

    def remove_node(self, node_id: str) -> tuple[Node, list[Connection]]:
        """Remove a node and every connection touching it; returns both."""
        node = self.node(node_id)
        removed = self.connections_of(node_id)
        for connection in removed:
            del self._connections[connection.id]
        del self._nodes[node_id]
        return node, removed

    def set_params(self, node_id: str, params: ComponentParams) -> None:
        self.node(node_id).params = params

    def set_label(self, node_id: str, label: str) -> None:
        label = label.strip()
        if not label:
            raise TopologyError("A component label cannot be empty")
        self.node(node_id).label = label

    def set_position(self, node_id: str, position: tuple[float, float]) -> None:
        self.node(node_id).position = (float(position[0]), float(position[1]))

    def check_connection(self, source: PortRef, target: PortRef) -> ConnectionCheck:
        """Evaluate the connection rules without modifying the graph."""
        if not (self.has_node(source.node_id) and self.has_node(target.node_id)):
            return ConnectionCheck(False, "Unknown component")
        if source.node_id == target.node_id:
            return ConnectionCheck(False, "A component cannot connect to itself")
        try:
            src_spec = self.port_spec(source)
            dst_spec = self.port_spec(target)
        except TopologyError as exc:
            return ConnectionCheck(False, str(exc))
        if not src_spec.is_output or not dst_spec.is_input:
            return ConnectionCheck(False, "Connections run from an output to an input")
        if src_spec.kind is not dst_spec.kind:
            if src_spec.kind is PortKind.LO:
                return ConnectionCheck(False, "An LO output can only drive a mixer LO port")
            return ConnectionCheck(False, "Signal outputs cannot drive an LO port")
        if self.driver_of(target) is not None:
            return ConnectionCheck(False, f"{dst_spec.label} input is already connected")
        if not dst_spec.tap:
            for existing in self.connections_from(source.node_id, source.port):
                if not self.is_tap(existing.target):
                    other = self.node(existing.target.node_id).label
                    return ConnectionCheck(False, f"Output already feeds {other} (use a probe to tap it)")
        if self.find_path(target.node_id, source.node_id) is not None:
            return ConnectionCheck(False, "Connection would create a feedback loop")
        return _ACCEPT

    def connect(self, source: PortRef, target: PortRef, connection_id: str | None = None) -> Connection:
        check = self.check_connection(source, target)
        if not check:
            raise ConnectionRejected(check.reason)
        connection = Connection(connection_id or self.new_connection_id(), source, target)
        if connection.id in self._connections:
            raise TopologyError(f"Duplicate connection id '{connection.id}'")
        self._connections[connection.id] = connection
        return connection

    def add_connection(self, connection: Connection) -> Connection:
        """Re-insert a known connection (undo/redo, deserialisation), enforcing the rules."""
        return self.connect(connection.source, connection.target, connection.id)

    def remove_connection(self, connection_id: str) -> Connection:
        connection = self.connection(connection_id)
        del self._connections[connection_id]
        return connection

    # ----------------------------------------------------------------- analysis

    def find_path(self, start: str, goal: str) -> list[str] | None:
        """Breadth-first search for a directed path ``start → … → goal``."""
        if start == goal:
            return [start]
        previous: dict[str, str] = {}
        queue = deque([start])
        seen = {start}
        while queue:
            current = queue.popleft()
            for nxt in self.successors(current):
                if nxt in seen:
                    continue
                previous[nxt] = current
                if nxt == goal:
                    path = [goal]
                    while path[-1] != start:
                        path.append(previous[path[-1]])
                    return list(reversed(path))
                seen.add(nxt)
                queue.append(nxt)
        return None

    def find_cycle(self) -> list[str] | None:
        """Return the node ids of one directed cycle, or ``None`` if acyclic."""
        white, grey, black = 0, 1, 2
        colour = dict.fromkeys(self._nodes, white)
        stack_path: list[str] = []

        def visit(node_id: str) -> list[str] | None:
            colour[node_id] = grey
            stack_path.append(node_id)
            for nxt in self.successors(node_id):
                if colour.get(nxt) == grey:
                    return stack_path[stack_path.index(nxt):]
                if colour.get(nxt) == white:
                    found = visit(nxt)
                    if found:
                        return found
            stack_path.pop()
            colour[node_id] = black
            return None

        for node_id in self._nodes:
            if colour[node_id] == white:
                cycle = visit(node_id)
                if cycle:
                    return cycle
        return None

    def topological_order(self) -> list[str]:
        """Kahn's algorithm; signal-flow order of all nodes.

        Raises:
            TopologyError: if the graph contains a cycle.
        """
        indegree = dict.fromkeys(self._nodes, 0)
        for connection in self._connections.values():
            indegree[connection.target.node_id] += 1
        ready = deque(node_id for node_id, degree in indegree.items() if degree == 0)
        order: list[str] = []
        while ready:
            node_id = ready.popleft()
            order.append(node_id)
            for nxt in self.successors(node_id):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    ready.append(nxt)
        if len(order) != len(self._nodes):
            raise TopologyError("The topology contains a feedback loop")
        return order

    # ---------------------------------------------------------------------- ids

    def new_node_id(self, prefix: str) -> str:
        base = re.sub(r"[^a-z0-9]", "", prefix.lower()) or "node"
        for index in itertools.count(1):
            candidate = f"{base}{index}"
            if candidate not in self._nodes:
                return candidate
        raise AssertionError("unreachable")

    def new_label(self, prefix: str) -> str:
        used = {node.label for node in self._nodes.values()}
        for index in itertools.count(1):
            candidate = f"{prefix}-{index}"
            if candidate not in used:
                return candidate
        raise AssertionError("unreachable")

    def new_connection_id(self) -> str:
        for index in itertools.count(len(self._connections) + 1):
            candidate = f"c{index}"
            if candidate not in self._connections:
                return candidate
        raise AssertionError("unreachable")

    # ------------------------------------------------------------------ copying

    def copy(self) -> TopologyGraph:
        """Independent copy, safe to hand to another thread."""
        clone = TopologyGraph(self._resolver, name=self.name, description=self.description)
        clone._nodes = {node_id: replace(node) for node_id, node in self._nodes.items()}
        clone._connections = dict(self._connections)
        return clone

    def replace_contents(self, other: TopologyGraph) -> None:
        """Adopt the nodes, connections and metadata of another graph."""
        self._nodes = {node_id: replace(node) for node_id, node in other._nodes.items()}
        self._connections = dict(other._connections)
        self.name = other.name
        self.description = other.description

    def node_ids(self) -> Iterable[str]:
        return list(self._nodes)
