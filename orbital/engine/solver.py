"""Graph → signal chains → stage models.

The solver walks the topology graph from every source along non-tap signal
connections. For each stage it resolves the operating point (input frequency, channel
bandwidth and — for converters — the LO drive from the node wired to the LO port),
asks the component definition for its stage model and runs the component's own
operating checks. Cascade evaluation is delegated to :mod:`orbital.engine.metrics`.

The solver only depends on the abstract component roles, never on concrete component
types, so new components need no solver changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from orbital.components.base import (
    LoSourceDefinition,
    ProbeDefinition,
    SourceDefinition,
    StageDefinition,
)
from orbital.components.registry import ComponentRegistry
from orbital.core import units
from orbital.core.issues import Issue, IssueCollector
from orbital.core.units import REFERENCE_TEMPERATURE_K
from orbital.engine.metrics import EvaluatedStage, evaluate_chain
from orbital.engine.results import ChainResult, ProbeReading
from orbital.engine.stage import LoDrive, OperatingPoint
from orbital.topology.connection import PortRef
from orbital.topology.graph import Node, TopologyGraph


@dataclass(frozen=True, slots=True)
class SolveOutput:
    chains: tuple[ChainResult, ...]
    probes: tuple[ProbeReading, ...]
    issues: tuple[Issue, ...]


class CascadeSolver:
    def __init__(self, registry: ComponentRegistry, reference_k: float = REFERENCE_TEMPERATURE_K) -> None:
        self._registry = registry
        self._reference_k = reference_k

    def solve(self, graph: TopologyGraph) -> SolveOutput:
        found = IssueCollector()
        sources = sorted(
            (n for n in graph if isinstance(self._registry.get(n.type_id), SourceDefinition)),
            key=lambda n: (n.label, n.id),
        )
        chains = []
        for source in sources:
            chain = self._solve_chain(graph, source, found)
            if chain is not None:
                chains.append(chain)
        probes = self._read_probes(graph, chains)
        return SolveOutput(tuple(chains), tuple(probes), tuple(found.issues))

    # ------------------------------------------------------------------ chains

    def _solve_chain(self, graph: TopologyGraph, source_node: Node, found: IssueCollector) -> ChainResult | None:
        source_def = self._registry.get(source_node.type_id)
        assert isinstance(source_def, SourceDefinition)
        try:
            source_model = source_def.source_model(source_node.params)
        except ValueError as exc:
            found.error("SOURCE_INVALID", f"{source_node.label}: {exc}", nodes=[source_node.id])
            return None

        stages: list[EvaluatedStage] = []
        connection_ids: list[str] = []
        lo_connection_ids: list[str] = []
        interrupted_at: str | None = None
        frequency = source_model.carrier_frequency_hz
        current, out_port = source_node, source_def.signal_output
        visited = {source_node.id}

        while out_port is not None:
            connection = graph.downstream_connection(current.id, out_port.name)
            if connection is None:
                break
            node = graph.node(connection.target.node_id)
            definition = self._registry.get(node.type_id)
            if node.id in visited or not isinstance(definition, StageDefinition):
                break

            lo_drive: LoDrive | None = None
            if definition.lo_input is not None:
                lo_connection = graph.driver_of(PortRef(node.id, definition.lo_input.name))
                if lo_connection is None:
                    interrupted_at = node.id  # reported as MIXER_NO_LO by the topology validator
                    break
                lo_node = graph.node(lo_connection.source.node_id)
                lo_def = self._registry.get(lo_node.type_id)
                if not isinstance(lo_def, LoSourceDefinition):
                    found.error("LO_INVALID", f"{node.label}: LO port is not driven by an oscillator.", nodes=[node.id])
                    interrupted_at = node.id
                    break
                lo_drive = lo_def.lo_drive(lo_node.params, lo_node.id)
                lo_connection_ids.append(lo_connection.id)

            operating_point = OperatingPoint(frequency, source_model.channel_bandwidth_hz, lo_drive)
            try:
                model = definition.stage_model(node.params, operating_point)
                output_frequency = model.output_frequency_at(frequency)
                if not output_frequency > 0.0:
                    raise ValueError("the output frequency is not positive")
            except ValueError as exc:
                found.error("STAGE_INVALID", f"{node.label}: {exc}.", nodes=[node.id])
                interrupted_at = node.id
                if lo_drive is not None:
                    lo_connection_ids.pop()
                break

            for finding in definition.operating_checks(node.params, operating_point, model):
                found.add(finding.severity, finding.code, f"{node.label}: {finding.message}.",
                          nodes=[node.id], hint=finding.hint)

            stages.append(EvaluatedStage(node, definition, model, operating_point))
            connection_ids.append(connection.id)
            visited.add(node.id)
            frequency = output_frequency
            current, out_port = node, definition.signal_output

        return evaluate_chain(
            source_node,
            source_model,
            stages,
            complete=interrupted_at is None,
            interrupted_at=interrupted_at,
            connection_ids=connection_ids,
            lo_connection_ids=lo_connection_ids,
            reference_k=self._reference_k,
        )

    # ------------------------------------------------------------------ probes

    def _read_probes(self, graph: TopologyGraph, chains: list[ChainResult]) -> list[ProbeReading]:
        readings: list[ProbeReading] = []
        for node in graph:
            definition = self._registry.get(node.type_id)
            if not isinstance(definition, ProbeDefinition) or definition.signal_input is None:
                continue
            driver = graph.driver_of(PortRef(node.id, definition.signal_input.name))
            if driver is None:
                continue
            tapped = driver.source.node_id
            for chain_index, chain in enumerate(chains):
                point = chain.point_index(tapped)
                if point is None:
                    continue
                signal_w = float(units.dbm_to_watts(chain.signal_dbm_at(point)))
                noise_w = float(units.dbm_to_watts(chain.noise_dbm_at(point)))
                readings.append(
                    ProbeReading(
                        node_id=node.id,
                        label=node.label,
                        instrument=definition.instrument,
                        tapped_node_id=tapped,
                        chain_index=chain_index,
                        point_index=point,
                        frequency_hz=chain.frequency_at(point),
                        signal_power_dbm=chain.signal_dbm_at(point),
                        noise_power_dbm=chain.noise_dbm_at(point),
                        total_power_dbm=float(units.watts_to_dbm(signal_w + noise_w)),
                        snr_db=chain.snr_db_at(point),
                    )
                )
                break
        return readings
