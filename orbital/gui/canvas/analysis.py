"""Translate a :class:`SimulationResult` into visual state for canvas items.

Pure functions, no Qt: the scene calls :func:`analyse` once per result and hands each
item its own small immutable record, so items never dig through engine results.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from enum import Enum, auto

import numpy as np

from orbital.core.formatting import format_dbm, format_frequency, format_number
from orbital.core.issues import Issue, Severity
from orbital.engine.results import ProbeReading, SimulationResult, SpectrumTrace
from orbital.topology.graph import TopologyGraph

TRACE_POINTS = 72


class WireState(Enum):
    IDLE = auto()
    ACTIVE = auto()
    LO = auto()
    PROBE = auto()
    WARNING = auto()
    ERROR = auto()


@dataclass(frozen=True, slots=True)
class NodeAnalysis:
    in_path: bool = False
    """Part of an analysed chain (or driving / probing one)."""
    severity: Severity | None = None
    """Worst warning/error attached to the node (``INFO`` is not shown as a badge)."""
    issues: tuple[Issue, ...] = ()
    noise_fraction: float | None = None
    """Share of the system noise temperature contributed by this node."""
    noise_k: float | None = None
    dominant: bool = False
    level_dbm: float | None = None
    frequency_hz: float | None = None
    """Carrier frequency at the node output."""
    input_frequency_hz: float | None = None
    """Carrier frequency at a stage input (what a filter or amplifier should be tuned to)."""
    snr_db: float | None = None
    note: str | None = None
    reading: ProbeReading | None = None
    trace: tuple[float, ...] = ()
    """Normalised (0…1) miniature spectrum for the probe the analyser displays."""


@dataclass(frozen=True, slots=True)
class WireAnalysis:
    state: WireState = WireState.IDLE
    detail: str = ""


@dataclass(frozen=True, slots=True)
class CanvasAnalysis:
    nodes: dict[str, NodeAnalysis] = field(default_factory=dict)
    wires: dict[str, WireAnalysis] = field(default_factory=dict)
    architecture: str = ""
    frequency_plan: tuple[float, ...] = ()
    connection_frequency: dict[str, float] = field(default_factory=dict)
    """Carrier frequency travelling on each signal connection (for auto-tuning inserts)."""


def miniature_trace(spectrum: SpectrumTrace, points: int = TRACE_POINTS) -> tuple[float, ...]:
    """Peak-preserving decimation of a spectrum trace, normalised to 0…1."""
    values = np.asarray(spectrum.total_dbm, dtype=float)
    if values.size == 0:
        return ()
    edges = np.linspace(0, values.size, points + 1).astype(int)
    pooled = np.array([values[a:max(b, a + 1)].max() for a, b in zip(edges[:-1], edges[1:], strict=True)])
    low = spectrum.noise_floor_dbm - 6.0
    high = max(spectrum.peak_dbm, low + 10.0) + 2.0
    return tuple(float(v) for v in np.clip((pooled - low) / (high - low), 0.0, 1.0))


def analyse(result: SimulationResult, graph: TopologyGraph) -> CanvasAnalysis:
    nodes: dict[str, NodeAnalysis] = {}
    wires: dict[str, WireAnalysis] = {}
    connection_frequency: dict[str, float] = {}
    lo_targets: dict[str, list[str]] = defaultdict(list)

    for chain in result.chains:
        kpis = chain.kpis
        source = chain.source
        t_sys = kpis.system_noise_temperature_k
        nodes[source.node_id] = NodeAnalysis(
            in_path=True,
            noise_fraction=source.antenna_temperature_k / t_sys if t_sys > 0 else None,
            noise_k=source.antenna_temperature_k,
            dominant=kpis.dominant_contributor_id == source.node_id,
            level_dbm=source.signal_power_dbm,
            frequency_hz=source.frequency_hz,
            snr_db=source.snr_db,
        )
        for stage in chain.stages:
            nodes[stage.node_id] = NodeAnalysis(
                in_path=True,
                noise_fraction=stage.contribution_fraction,
                noise_k=stage.contribution_k,
                dominant=kpis.dominant_contributor_id == stage.node_id,
                level_dbm=stage.signal_power_dbm,
                frequency_hz=stage.output_frequency_hz,
                input_frequency_hz=stage.input_frequency_hz,
                snr_db=stage.snr_db,
            )
            if stage.lo_source_id:
                lo_targets[stage.lo_source_id].append(stage.label)

        for connection_id in chain.connection_ids:
            if not graph.has_connection(connection_id):
                continue
            point = chain.point_index(graph.connection(connection_id).source.node_id)
            if point is None:
                continue
            frequency = chain.frequency_at(point)
            connection_frequency[connection_id] = frequency
            wires[connection_id] = WireAnalysis(
                WireState.ACTIVE,
                f"{format_dbm(chain.signal_dbm_at(point))} at {format_frequency(frequency)}"
                f"  ·  SNR {format_number(chain.snr_db_at(point), 1)} dB",
            )
        for stage in chain.stages:
            if stage.lo_frequency_hz is None:
                continue
            for connection_id in chain.lo_connection_ids:
                if graph.has_connection(connection_id) and graph.connection(connection_id).target.node_id == stage.node_id:
                    wires[connection_id] = WireAnalysis(
                        WireState.LO, f"LO {format_frequency(stage.lo_frequency_hz)} → {stage.label}"
                    )

    for lo_id, labels in lo_targets.items():
        nodes[lo_id] = NodeAnalysis(in_path=True, note="drives " + ", ".join(labels))

    trace_owner = result.spectrum.probe_node_id if result.spectrum is not None else None
    for reading in result.probes:
        trace = miniature_trace(result.spectrum) if (reading.node_id == trace_owner and result.spectrum) else ()
        nodes[reading.node_id] = NodeAnalysis(
            in_path=True,
            level_dbm=reading.signal_power_dbm,
            frequency_hz=reading.frequency_hz,
            snr_db=reading.snr_db,
            reading=reading,
            trace=trace,
        )

    for connection in graph.connections:
        if connection.id in wires:
            continue
        if graph.is_tap(connection.target) and result.probe(connection.target.node_id) is not None:
            wires[connection.id] = WireAnalysis(WireState.PROBE, "Measurement tap (non-loading)")

    # Issues override the plain path state.
    for node in graph.nodes:
        issues = tuple(result.issues_for_node(node.id))
        if not issues:
            continue
        nodes[node.id] = replace(
            nodes.get(node.id, NodeAnalysis()), severity=result.node_severity(node.id), issues=issues
        )
    for connection in graph.connections:
        severity = result.connection_severity(connection.id)
        if severity is None:
            continue
        messages = "\n".join(i.message for i in result.issues if connection.id in i.connection_ids)
        state = WireState.ERROR if severity is Severity.ERROR else WireState.WARNING
        wires[connection.id] = WireAnalysis(state, messages)

    primary = result.primary
    return CanvasAnalysis(
        nodes=nodes,
        wires=wires,
        architecture=primary.architecture if primary else "",
        frequency_plan=primary.frequency_plan if primary else (),
        connection_frequency=connection_frequency,
    )
