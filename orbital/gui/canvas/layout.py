"""Automatic tidy layout: signal chains left-to-right, LOs below mixers, probes above taps.

Pure graph code (no Qt) so it can be tested and reused by any front-end.
"""

from __future__ import annotations

from orbital.components.base import PortDirection, PortKind
from orbital.gui.canvas.style import NODE_WIDTH, PROBE_WIDTH
from orbital.topology.connection import PortRef
from orbital.topology.graph import TopologyGraph

SPACING = 200.0
LO_OFFSET = 200.0
PROBE_OFFSET = -180.0
ROW_PITCH = 560.0

Position = tuple[float, float]


def _signal_port(graph: TopologyGraph, node_id: str, direction: PortDirection) -> str | None:
    for spec in graph.ports_of(node_id):
        if spec.kind is PortKind.SIGNAL and spec.direction is direction and not spec.tap:
            return spec.name
    return None


def _walk(graph: TopologyGraph, start: str, placed: set[str]) -> list[str]:
    chain = [start]
    current = start
    while True:
        port = _signal_port(graph, current, PortDirection.OUTPUT)
        if port is None:
            break
        connection = graph.downstream_connection(current, port)
        if connection is None or connection.target.node_id in placed or connection.target.node_id in chain:
            break
        current = connection.target.node_id
        chain.append(current)
    return chain


def auto_layout(graph: TopologyGraph) -> dict[str, Position]:
    """Return a tidy position for every node of ``graph``."""
    positions: dict[str, Position] = {}
    placed: set[str] = set()

    def has_upstream(node_id: str) -> bool:
        port = _signal_port(graph, node_id, PortDirection.INPUT)
        return port is not None and graph.driver_of(PortRef(node_id, port)) is not None

    def is_chain_member(node_id: str) -> bool:
        ports = graph.ports_of(node_id)
        return any(p.kind is PortKind.SIGNAL and not p.tap for p in ports) and not any(p.tap for p in ports)

    nodes = sorted(graph.nodes, key=lambda n: (n.position[1], n.position[0], n.label))
    sources = [n.id for n in nodes if is_chain_member(n.id) and _signal_port(graph, n.id, PortDirection.INPUT) is None]
    fragments = [n.id for n in nodes if is_chain_member(n.id) and n.id not in sources and not has_upstream(n.id)]

    row = 0
    for start in [*sources, *fragments]:
        if start in placed:
            continue
        chain = _walk(graph, start, placed)
        y = row * ROW_PITCH
        for index, node_id in enumerate(chain):
            positions[node_id] = (index * SPACING, y)
            placed.add(node_id)
        _place_satellites(graph, chain, y, positions, placed)
        row += 1

    leftovers = [n.id for n in nodes if n.id not in placed]
    if leftovers:
        y = row * ROW_PITCH if row else 0.0
        for index, node_id in enumerate(leftovers):
            positions[node_id] = (index * SPACING, y)
    return positions


def _place_satellites(
    graph: TopologyGraph, chain: list[str], y: float, positions: dict[str, Position], placed: set[str]
) -> None:
    """LO sources under the converters they drive; probes above the points they tap."""
    probe_slots: dict[str, int] = {}
    for node_id in chain:
        x = positions[node_id][0]
        for spec in graph.ports_of(node_id):
            if spec.kind is PortKind.LO and spec.is_input:
                driver = graph.driver_of(PortRef(node_id, spec.name))
                if driver is not None and driver.source.node_id not in placed:
                    positions[driver.source.node_id] = (x, y + LO_OFFSET)
                    placed.add(driver.source.node_id)
        for connection in graph.connections_from(node_id):
            target = connection.target.node_id
            if target in placed or not graph.is_tap(connection.target):
                continue
            slot = probe_slots.get(node_id, 0)
            probe_slots[node_id] = slot + 1
            probe_x = x + NODE_WIDTH + (SPACING - NODE_WIDTH) / 2.0 - PROBE_WIDTH / 2.0 + slot * SPACING
            positions[target] = (probe_x, y + PROBE_OFFSET)
            placed.add(target)
