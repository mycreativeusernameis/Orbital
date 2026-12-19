"""Simulation facade: one call turns a topology snapshot into a complete result.

``Simulator.run`` is pure and thread-agnostic: it reads only the graph snapshot it is
given, so the GUI can execute it on a worker thread.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from orbital.components.base import InstrumentKind
from orbital.components.registry import ComponentRegistry
from orbital.core.units import REFERENCE_TEMPERATURE_K
from orbital.engine.results import ChainResult, ProbeReading, SimulationResult, SpectrumTrace
from orbital.engine.solver import CascadeSolver
from orbital.engine.spectrum import SpectrumSettings, point_label, synthesize_spectrum
from orbital.engine.validation import validate_chains
from orbital.topology.graph import TopologyGraph
from orbital.topology.topology_validator import validate_topology


@dataclass(frozen=True)
class SimulationRequest:
    revision: int
    graph: TopologyGraph
    """A private snapshot (``TopologyGraph.copy()``); never mutated by the engine."""
    spectrum: SpectrumSettings = field(default_factory=SpectrumSettings)


class Simulator:
    def __init__(self, registry: ComponentRegistry, reference_k: float = REFERENCE_TEMPERATURE_K) -> None:
        self._registry = registry
        self._solver = CascadeSolver(registry, reference_k)

    def run(self, request: SimulationRequest) -> SimulationResult:
        started = time.perf_counter()
        graph = request.graph
        issues = validate_topology(graph, self._registry)
        output = self._solver.solve(graph)
        issues.extend(output.issues)
        issues.extend(validate_chains(output.chains))
        issues.sort(key=lambda issue: -issue.severity)
        spectrum = self._spectrum(output.chains, output.probes, request.spectrum)
        return SimulationResult(
            revision=request.revision,
            chains=output.chains,
            probes=output.probes,
            issues=tuple(issues),
            spectrum=spectrum,
            elapsed_s=time.perf_counter() - started,
            node_count=len(graph),
            connection_count=len(graph.connections),
        )

    @staticmethod
    def _spectrum(
        chains: tuple[ChainResult, ...], probes: tuple[ProbeReading, ...], settings: SpectrumSettings
    ) -> SpectrumTrace | None:
        if not chains:
            return None
        located = resolve_measurement_point(chains, probes, settings.probe_node_id)
        chain_index, point, probe_id, label = located
        return synthesize_spectrum(
            chains[chain_index],
            point,
            chain_index=chain_index,
            span_hz=settings.span_hz,
            rbw_hz=settings.rbw_hz,
            points=settings.points,
            probe_node_id=probe_id,
            label=label,
        )


def resolve_measurement_point(
    chains: tuple[ChainResult, ...], probes: tuple[ProbeReading, ...], requested: str | None
) -> tuple[int, int, str | None, str]:
    """Pick ``(chain index, point index, probe node id, label)`` for the spectrum.

    Priority: the requested analyser/node → the first spectrum analyser on the
    primary chain → the output of the primary chain.
    """
    if requested:
        for probe in probes:
            if probe.node_id == requested:
                chain = chains[probe.chain_index]
                return probe.chain_index, probe.point_index, probe.node_id, (
                    f"{probe.label} · {point_label(chain, probe.point_index)}"
                )
        for index, chain in enumerate(chains):
            point = chain.point_index(requested)
            if point is not None:
                return index, point, None, point_label(chain, point)
    for probe in probes:
        if probe.chain_index == 0 and probe.instrument is InstrumentKind.SPECTRUM:
            return 0, probe.point_index, probe.node_id, f"{probe.label} · {point_label(chains[0], probe.point_index)}"
    last = chains[0].point_count - 1
    return 0, last, None, point_label(chains[0], last)
