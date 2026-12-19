"""Whole-graph structural validation.

Connection rules are enforced on mutation by :class:`~orbital.topology.graph.TopologyGraph`;
this module re-checks them defensively and adds the rules that only make sense for the
graph as a whole: missing signal source, unconnected nodes, stages outside the signal
path, mixers without an LO, probes tapping nothing useful, feedback loops.
"""

from __future__ import annotations

from collections import Counter, deque

from orbital.components.base import ComponentRole, PortKind
from orbital.components.registry import ComponentRegistry
from orbital.core.issues import Issue, IssueCollector
from orbital.topology.connection import PortRef
from orbital.topology.graph import TopologyGraph


def signal_reachable(graph: TopologyGraph, registry: ComponentRegistry) -> set[str]:
    """Nodes reachable from any source through non-tap signal connections."""
    sources = [n.id for n in graph if registry.get(n.type_id).role is ComponentRole.SOURCE]
    reached = set(sources)
    queue = deque(sources)
    while queue:
        node_id = queue.popleft()
        for connection in graph.connections_from(node_id):
            target_spec = graph.port_spec(connection.target)
            if target_spec.tap or target_spec.kind is not PortKind.SIGNAL:
                continue
            if connection.target.node_id not in reached:
                reached.add(connection.target.node_id)
                queue.append(connection.target.node_id)
    return reached


def validate_topology(graph: TopologyGraph, registry: ComponentRegistry) -> list[Issue]:
    """Return every structural issue of the graph (empty list = structurally sound)."""
    found = IssueCollector()
    if len(graph) == 0:
        found.info("EMPTY", "The topology is empty — drag components from the library onto the canvas.")
        return found.issues

    _check_connection_rules(graph, found)

    cycle = graph.find_cycle()
    if cycle:
        labels = " → ".join(graph.node(n).label for n in cycle)
        found.error("CYCLE", f"Feedback loop detected: {labels}", nodes=cycle)

    roles = {node.id: registry.get(node.type_id).role for node in graph}
    sources = [node_id for node_id, role in roles.items() if role is ComponentRole.SOURCE]
    if not sources:
        found.error(
            "NO_SOURCE",
            "No signal source: add an Rx Antenna to start the receiver chain.",
            hint="Drag 'Rx Antenna' from the Antennas category.",
        )
    elif len(sources) > 1:
        labels = ", ".join(sorted(graph.node(s).label for s in sources))
        found.info(
            "MULTIPLE_SOURCES",
            f"{len(sources)} receiver chains ({labels}); the dashboard shows the first one.",
            nodes=sources,
        )

    reachable = signal_reachable(graph, registry)
    for node in graph:
        definition = registry.get(node.type_id)
        role = roles[node.id]
        if not graph.connections_of(node.id):
            found.warning("UNCONNECTED", f"{node.label} is not connected.", nodes=[node.id])
            continue
        if role is ComponentRole.STAGE and node.id not in reachable:
            found.warning(
                "NOT_IN_SIGNAL_PATH",
                f"{node.label} is not fed by an antenna and is excluded from the analysis.",
                nodes=[node.id],
            )
        lo_port = definition.lo_input
        if role is ComponentRole.STAGE and lo_port is not None and node.id in reachable:
            if graph.driver_of(PortRef(node.id, lo_port.name)) is None:
                found.error(
                    "MIXER_NO_LO",
                    f"{node.label} has no local oscillator connected to its LO port.",
                    nodes=[node.id],
                    hint="Connect a Local Oscillator output to the mixer's LO port.",
                )
        if role is ComponentRole.PROBE:
            signal_in = definition.signal_input
            driver = graph.driver_of(PortRef(node.id, signal_in.name)) if signal_in else None
            if driver is not None and driver.source.node_id not in reachable:
                found.warning(
                    "PROBE_OFF_PATH",
                    f"{node.label} taps a point outside the analysed signal path.",
                    nodes=[node.id],
                    connections=[driver.id],
                )
        if role is ComponentRole.SOURCE:
            out = definition.signal_output
            if out is not None and graph.downstream_connection(node.id, out.name) is None:
                found.info("SOURCE_NO_STAGES", f"{node.label} does not feed any receiver stage.", nodes=[node.id])
    return found.issues


def _check_connection_rules(graph: TopologyGraph, found: IssueCollector) -> None:
    """Defensive re-check of per-connection rules (e.g. for hand-edited files)."""
    drivers = Counter(connection.target for connection in graph.connections)
    for connection in graph.connections:
        source = graph.port_spec(connection.source)
        target = graph.port_spec(connection.target)
        if not (source.is_output and target.is_input) or source.kind is not target.kind:
            found.error(
                "INVALID_CONNECTION",
                f"Invalid connection {graph.node(connection.source.node_id).label} → "
                f"{graph.node(connection.target.node_id).label}: incompatible ports.",
                nodes=[connection.source.node_id, connection.target.node_id],
                connections=[connection.id],
            )
        if drivers[connection.target] > 1:
            found.error(
                "MULTIPLE_DRIVERS",
                f"{graph.node(connection.target.node_id).label}.{target.label} has more than one driver.",
                nodes=[connection.target.node_id],
                connections=[connection.id],
            )
    fan_out: Counter[PortRef] = Counter(
        connection.source for connection in graph.connections if not graph.is_tap(connection.target)
    )
    for ref, count in fan_out.items():
        if count > 1:
            found.error(
                "OUTPUT_FAN_OUT",
                f"{graph.node(ref.node_id).label} output drives {count} inputs; use probes to tap it.",
                nodes=[ref.node_id],
            )
