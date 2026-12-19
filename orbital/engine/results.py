"""Immutable result types produced by the simulation engine.

Results are frozen dataclasses so they can cross from the worker thread to the GUI
thread without copying or locking.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from orbital.components.base import InstrumentKind
from orbital.core.issues import Issue, Severity
from orbital.engine.stage import SourceModel, StageKind, StageModel


@dataclass(frozen=True, slots=True)
class SourceResult:
    """Signal and noise at the antenna terminals (point 0 of a chain)."""

    node_id: str
    label: str
    model: SourceModel
    frequency_hz: float
    incident_power_dbm: float
    signal_power_dbm: float
    antenna_gain_dbi: float
    antenna_temperature_k: float
    channel_bandwidth_hz: float
    noise_power_dbm: float
    """k·T_ant·B — antenna noise alone."""
    snr_db: float
    """Input SNR: signal against antenna noise only."""


@dataclass(frozen=True, slots=True)
class StageResult:
    """Spot-frequency analysis of one stage (point ``index`` of a chain)."""

    index: int
    node_id: str
    label: str
    type_id: str
    kind: StageKind
    model: StageModel
    input_frequency_hz: float
    output_frequency_hz: float
    gain_db: float
    noise_figure_db: float
    noise_temperature_k: float
    cumulative_gain_db: float
    cumulative_noise_figure_db: float
    cumulative_noise_temperature_k: float
    """Receiver-added Te of stages 1…index, referred to the antenna terminals."""
    contribution_k: float
    """This stage's input-referred noise temperature contribution."""
    contribution_fraction: float
    """contribution_k / T_sys."""
    signal_power_dbm: float
    noise_power_dbm: float
    snr_db: float
    noise_density_dbm_hz: float
    lo_frequency_hz: float | None = None
    lo_source_id: str | None = None
    image_frequency_hz: float | None = None
    image_rejection_db: float | None = None
    passband_hz: tuple[float, float] | None = None
    output_p1db_dbm: float | None = None


@dataclass(frozen=True, slots=True)
class SystemKpis:
    """System-level figures of merit of a chain."""

    composite_noise_factor: float
    composite_noise_figure_db: float
    receiver_noise_temperature_k: float
    antenna_noise_temperature_k: float
    system_noise_temperature_k: float
    total_gain_db: float
    antenna_gain_dbi: float
    g_over_t_db_k: float
    input_signal_power_dbm: float
    output_signal_power_dbm: float
    input_snr_db: float
    output_snr_db: float
    snr_degradation_db: float
    noise_bandwidth_hz: float
    input_noise_power_dbm: float
    """k·T_sys·B referred to the antenna terminals."""
    output_noise_power_dbm: float
    """k·T_sys·B·G at the receiver output."""
    input_noise_density_dbm_hz: float
    output_noise_density_dbm_hz: float
    carrier_to_noise_density_db_hz: float
    output_frequency_hz: float
    dominant_contributor_id: str
    """Receiver stage with the largest noise contribution (the antenna if there are no stages)."""
    dominant_contributor_label: str
    dominant_contribution_fraction: float
    """Its share of T_sys."""


@dataclass(frozen=True, slots=True)
class FrequencyConversion:
    """One frequency translation of the chain (frequency plan entry)."""

    node_id: str
    label: str
    rf_hz: float
    lo_hz: float
    if_hz: float
    image_hz: float | None
    injection: str
    image_rejection_db: float | None


@dataclass(frozen=True)
class ChainResult:
    """Complete analysis of one antenna-rooted signal chain."""

    source: SourceResult
    stages: tuple[StageResult, ...]
    kpis: SystemKpis
    complete: bool
    interrupted_at: str | None
    connection_ids: tuple[str, ...]
    lo_connection_ids: tuple[str, ...]
    noise_bandwidth_hz: float
    bandwidth_limiter_id: str | None
    conversions: tuple[FrequencyConversion, ...]
    architecture: str

    @property
    def node_ids(self) -> tuple[str, ...]:
        return (self.source.node_id, *(stage.node_id for stage in self.stages))

    @property
    def point_count(self) -> int:
        return len(self.stages) + 1

    def point_index(self, node_id: str) -> int | None:
        """0 for the antenna, k for the output of stage k, ``None`` if absent."""
        try:
            return self.node_ids.index(node_id)
        except ValueError:
            return None

    def stage_for(self, node_id: str) -> StageResult | None:
        return next((stage for stage in self.stages if stage.node_id == node_id), None)

    def label_at(self, point: int) -> str:
        return self.source.label if point == 0 else self.stages[point - 1].label

    def node_at(self, point: int) -> str:
        return self.source.node_id if point == 0 else self.stages[point - 1].node_id

    def frequency_at(self, point: int) -> float:
        return self.source.frequency_hz if point == 0 else self.stages[point - 1].output_frequency_hz

    def signal_dbm_at(self, point: int) -> float:
        return self.source.signal_power_dbm if point == 0 else self.stages[point - 1].signal_power_dbm

    def noise_dbm_at(self, point: int) -> float:
        return self.source.noise_power_dbm if point == 0 else self.stages[point - 1].noise_power_dbm

    def snr_db_at(self, point: int) -> float:
        return self.source.snr_db if point == 0 else self.stages[point - 1].snr_db

    @property
    def frequency_plan(self) -> tuple[float, ...]:
        """Carrier frequency after the antenna and after every conversion."""
        plan = [self.source.frequency_hz]
        plan.extend(conversion.if_hz for conversion in self.conversions)
        return tuple(plan)


@dataclass(frozen=True, slots=True)
class ProbeReading:
    """Measurement of an instrument probe tapping a chain point."""

    node_id: str
    label: str
    instrument: InstrumentKind
    tapped_node_id: str
    chain_index: int
    point_index: int
    frequency_hz: float
    signal_power_dbm: float
    noise_power_dbm: float
    total_power_dbm: float
    snr_db: float


@dataclass(frozen=True)
class SpectrumTrace:
    """Expected (noise-free) analyser display at one chain point.

    Power values are per resolution bandwidth (dBm in RBW). The GUI adds measurement
    fluctuations on top of ``total_dbm`` for a live display.
    """

    frequency_hz: np.ndarray
    total_dbm: np.ndarray
    noise_dbm: np.ndarray
    center_hz: float
    span_hz: float
    rbw_hz: float
    chain_index: int
    point_index: int
    point_label: str
    probe_node_id: str | None
    carrier_frequency_hz: float
    channel_bandwidth_hz: float
    signal_power_dbm: float
    noise_floor_dbm: float
    """Expected noise level per RBW at the carrier frequency."""
    peak_frequency_hz: float
    peak_dbm: float


@dataclass(frozen=True)
class SimulationResult:
    revision: int
    chains: tuple[ChainResult, ...]
    probes: tuple[ProbeReading, ...]
    issues: tuple[Issue, ...]
    spectrum: SpectrumTrace | None
    elapsed_s: float
    node_count: int
    connection_count: int

    @property
    def primary(self) -> ChainResult | None:
        return self.chains[0] if self.chains else None

    @cached_property
    def _node_issues(self) -> dict[str, list[Issue]]:
        grouped: dict[str, list[Issue]] = defaultdict(list)
        for issue in self.issues:
            for node_id in issue.node_ids:
                grouped[node_id].append(issue)
        return grouped

    @cached_property
    def _connection_issues(self) -> dict[str, list[Issue]]:
        grouped: dict[str, list[Issue]] = defaultdict(list)
        for issue in self.issues:
            for connection_id in issue.connection_ids:
                grouped[connection_id].append(issue)
        return grouped

    def issues_for_node(self, node_id: str) -> list[Issue]:
        return self._node_issues.get(node_id, [])

    def node_severity(self, node_id: str) -> Severity | None:
        issues = [i for i in self.issues_for_node(node_id) if i.severity > Severity.INFO]
        return max((i.severity for i in issues), default=None)

    def connection_severity(self, connection_id: str) -> Severity | None:
        issues = self._connection_issues.get(connection_id, [])
        return max((i.severity for i in issues if i.severity > Severity.INFO), default=None)

    def probe(self, node_id: str) -> ProbeReading | None:
        return next((p for p in self.probes if p.node_id == node_id), None)

    def chain_of(self, node_id: str) -> tuple[int, ChainResult] | None:
        for index, chain in enumerate(self.chains):
            if chain.point_index(node_id) is not None:
                return index, chain
        return None

    @property
    def error_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity is Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity is Severity.WARNING)

    @property
    def active_connection_ids(self) -> frozenset[str]:
        ids: set[str] = set()
        for chain in self.chains:
            ids.update(chain.connection_ids)
            ids.update(chain.lo_connection_ids)
        return frozenset(ids)
