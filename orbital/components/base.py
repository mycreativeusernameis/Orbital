"""Common component interface.

A *component definition* describes one component **type** (e.g. "LNA"): its identity,
ports, parameter model and behaviour. Component **instances** placed in a receiver are
graph nodes (:class:`orbital.topology.graph.Node`) that reference a definition by
``type_id`` and carry their own parameter values.

The simulation engine talks to components only through the four role-specific
abstract classes below, so new components plug in without engine changes:

* :class:`SourceDefinition`   — starts a signal chain (antennas);
* :class:`StageDefinition`    — two-port in the signal path (passives, amplifiers, mixers);
* :class:`LoSourceDefinition` — drives a converter's LO port (oscillators);
* :class:`ProbeDefinition`    — non-loading measurement tap (instruments).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, Generic, TypeVar

from orbital.components.params import ComponentParams
from orbital.core.issues import Severity
from orbital.engine.stage import LoDrive, OperatingPoint, SourceModel, StageModel


class ComponentCategory(StrEnum):
    """Library categories, in display order."""

    ANTENNAS = "Antennas"
    PASSIVE = "Passive Components"
    AMPLIFIERS = "Amplifiers"
    FREQUENCY_CONVERSION = "Frequency Conversion"
    OSCILLATORS = "Oscillators"
    INSTRUMENTS = "Measurement Instruments"

    @property
    def order(self) -> int:
        return list(ComponentCategory).index(self)


class ComponentRole(StrEnum):
    SOURCE = "source"
    STAGE = "stage"
    LO_SOURCE = "lo_source"
    PROBE = "probe"


class PortDirection(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class PortKind(StrEnum):
    SIGNAL = "signal"
    LO = "lo"


class PortSide(StrEnum):
    """Placement hint for the canvas; carries no electrical meaning."""

    LEFT = "left"
    RIGHT = "right"
    TOP = "top"
    BOTTOM = "bottom"


@dataclass(frozen=True, slots=True)
class PortSpec:
    """Declaration of a component port.

    ``tap`` marks a probe input: it may share a signal output that already drives
    another input, because an ideal instrument probe does not load the circuit.
    """

    name: str
    label: str
    direction: PortDirection
    kind: PortKind
    side: PortSide
    tap: bool = False

    @property
    def is_input(self) -> bool:
        return self.direction is PortDirection.INPUT

    @property
    def is_output(self) -> bool:
        return self.direction is PortDirection.OUTPUT


# Standard ports reused by the built-in components.
SIGNAL_IN = PortSpec("in", "IN", PortDirection.INPUT, PortKind.SIGNAL, PortSide.LEFT)
SIGNAL_OUT = PortSpec("out", "OUT", PortDirection.OUTPUT, PortKind.SIGNAL, PortSide.RIGHT)
LO_IN = PortSpec("lo", "LO", PortDirection.INPUT, PortKind.LO, PortSide.BOTTOM)
LO_OUT = PortSpec("lo_out", "LO", PortDirection.OUTPUT, PortKind.LO, PortSide.TOP)
PROBE_IN = PortSpec("in", "IN", PortDirection.INPUT, PortKind.SIGNAL, PortSide.BOTTOM, tap=True)


@dataclass(frozen=True, slots=True)
class Finding:
    """Component-level validation finding (the engine attaches node context)."""

    severity: Severity
    code: str
    message: str
    hint: str = ""


P = TypeVar("P", bound=ComponentParams)


class ComponentDefinition(ABC, Generic[P]):
    """Identity, ports, parameters and metadata of one component type."""

    type_id: ClassVar[str]
    """Stable unique identifier used in files, e.g. ``"amp.lna"``."""
    display_name: ClassVar[str]
    short_name: ClassVar[str]
    category: ClassVar[ComponentCategory]
    role: ClassVar[ComponentRole]
    description: ClassVar[str]
    label_prefix: ClassVar[str]
    """Prefix for automatic instance labels: ``"LNA"`` → ``LNA-1``, ``LNA-2`` …"""
    symbol: ClassVar[str]
    """Key of the schematic symbol drawn by the GUI."""
    params_model: ClassVar[type[ComponentParams]]
    ports: ClassVar[tuple[PortSpec, ...]]
    keywords: ClassVar[tuple[str, ...]] = ()
    order: ClassVar[int] = 100
    """Sort order inside the library category."""
    tags: ClassVar[frozenset[str]] = frozenset()
    """Semantic tags the engine may use for descriptions (e.g. ``"lna"``)."""

    # -- parameters ---------------------------------------------------------

    def default_params(self) -> P:
        return self.params_model()  # type: ignore[return-value]

    def parse_params(self, data: Mapping[str, Any]) -> P:
        """Validate raw (e.g. JSON) parameter data; missing keys take defaults."""
        return self.params_model.validated(dict(data))  # type: ignore[return-value]

    # -- ports --------------------------------------------------------------

    def port(self, name: str) -> PortSpec:
        for port in self.ports:
            if port.name == name:
                return port
        raise KeyError(f"{self.display_name} has no port '{name}'")

    def has_port(self, name: str) -> bool:
        return any(port.name == name for port in self.ports)

    @property
    def signal_output(self) -> PortSpec | None:
        return next((p for p in self.ports if p.is_output and p.kind is PortKind.SIGNAL), None)

    @property
    def signal_input(self) -> PortSpec | None:
        return next((p for p in self.ports if p.is_input and p.kind is PortKind.SIGNAL), None)

    @property
    def lo_input(self) -> PortSpec | None:
        return next((p for p in self.ports if p.is_input and p.kind is PortKind.LO), None)

    # -- presentation -------------------------------------------------------

    def summary(self, params: P) -> tuple[tuple[str, str], ...]:
        """Up to two ``(key, value)`` readouts shown on the canvas node."""
        return ()

    def tune(self, params: P, frequency_hz: float) -> P | None:
        """Return params re-centred on ``frequency_hz``, or ``None`` if not tunable."""
        return None

    def search_text(self) -> str:
        return " ".join(
            (self.display_name, self.short_name, self.category.value, self.description, *self.keywords)
        ).lower()


class SourceDefinition(ComponentDefinition[P], ABC):
    role: ClassVar[ComponentRole] = ComponentRole.SOURCE

    @abstractmethod
    def source_model(self, params: P) -> SourceModel:
        """Signal and noise delivered at the source's output terminals."""


class StageDefinition(ComponentDefinition[P], ABC):
    role: ClassVar[ComponentRole] = ComponentRole.STAGE

    @abstractmethod
    def stage_model(self, params: P, operating_point: OperatingPoint) -> StageModel:
        """Linear two-port model of this stage at the given operating point.

        Raises:
            ValueError: if the operating point is physically impossible for the stage.
        """

    def operating_checks(
        self, params: P, operating_point: OperatingPoint, model: StageModel
    ) -> Iterable[Finding]:
        """Component-specific validation at the operating point (frequency plan,
        drive levels, band coverage …). Messages are prefixed with the node label."""
        return ()

    def output_p1db_dbm(self, params: P) -> float | None:
        """Output 1 dB compression point for compression warnings, if specified."""
        return None


class LoSourceDefinition(ComponentDefinition[P], ABC):
    role: ClassVar[ComponentRole] = ComponentRole.LO_SOURCE

    @abstractmethod
    def lo_drive(self, params: P, node_id: str) -> LoDrive:
        """The LO signal delivered at the output port."""


class InstrumentKind(StrEnum):
    SPECTRUM = "spectrum"
    POWER = "power"


class ProbeDefinition(ComponentDefinition[P], ABC):
    role: ClassVar[ComponentRole] = ComponentRole.PROBE
    instrument: ClassVar[InstrumentKind]
