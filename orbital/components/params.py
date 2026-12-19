"""Parameter metadata and the validated parameter base model.

Every component declares its configurable parameters as a frozen Pydantic model whose
fields carry a :class:`Param` (numeric) or :class:`Choice` (enumeration) marker via
``typing.Annotated``::

    class LnaParams(ComponentParams):
        gain_db: Annotated[float, Param("Gain", DB, -30, 70)] = 30.0

The marker is the *single source of truth* for a parameter: its label, unit, display
scaling, valid range (enforced by Pydantic validation) and editor hints. The GUI
inspector generates its editors from it, so adding a parameter never requires GUI code.

Parameter models are immutable. Changing a value produces a new instance via
:meth:`ComponentParams.with_value`; immutability makes graph snapshots safe to hand to
the simulation worker thread.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import cache
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from orbital.core import units
from orbital.core.formatting import format_frequency, format_number

# ----------------------------------------------------------------------------
# Display units
# ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DisplayUnit:
    """Unit used to *display/edit* a value that is stored in SI.

    ``si_value = display_value × factor``.
    """

    symbol: str
    factor: float = 1.0

    def to_display(self, si_value: float) -> float:
        return si_value / self.factor

    def to_si(self, display_value: float) -> float:
        return display_value * self.factor


UNITLESS = DisplayUnit("")
DB = DisplayUnit("dB")
DBI = DisplayUnit("dBi")
DBM = DisplayUnit("dBm")
KELVIN = DisplayUnit("K")
HZ = DisplayUnit("Hz")
KHZ = DisplayUnit("kHz", 1e3)
MHZ = DisplayUnit("MHz", 1e6)
GHZ = DisplayUnit("GHz", 1e9)
METER = DisplayUnit("m")
DB_PER_METER = DisplayUnit("dB/m")


def auto_frequency_unit(hz: float) -> DisplayUnit:
    """Most readable display unit for a frequency (GHz, MHz, kHz or Hz)."""
    magnitude = abs(hz)
    for unit in (GHZ, MHZ, KHZ):
        if magnitude >= unit.factor:
            return unit
    return HZ


_NUMBER_WITH_UNIT = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\d\s].*)?")
_SI_PREFIXES = {"t": 1e12, "g": 1e9, "m": 1e6, "k": 1e3, "": 1.0}


def split_number(text: str) -> tuple[float, str]:
    """Split user input such as ``"−3.5 dB"`` into ``(-3.5, "dB")``.

    Accepts a typographic minus and a decimal comma.

    Raises:
        ParameterError: if the text does not start with a number.
    """
    cleaned = text.strip().replace("\u2212", "-").replace(",", ".")
    match = _NUMBER_WITH_UNIT.fullmatch(cleaned)
    if match is None:
        raise ParameterError(f"'{text.strip()}' is not a number")
    return float(match.group(1)), (match.group(2) or "").strip()


def parse_in_unit(text: str, unit: DisplayUnit) -> float:
    """Parse a value typed in ``unit`` (the unit symbol itself is optional); returns SI."""
    number, suffix = split_number(text)
    if suffix and suffix.lower() != unit.symbol.lower():
        expected = f"'{unit.symbol}'" if unit.symbol else "no unit"
        raise ParameterError(f"Unexpected unit '{suffix}' (expected {expected})")
    return unit.to_si(number)


def parse_frequency(text: str, default_unit: DisplayUnit = HZ) -> float:
    """Parse ``"11.7 GHz"``, ``"70M"``, ``"455 kHz"`` … into Hz.

    Prefixes are case-insensitive (``m`` means mega: millihertz is never meant here).
    Without a unit the number is taken in ``default_unit``.
    """
    number, suffix = split_number(text)
    if not suffix:
        return default_unit.to_si(number)
    lowered = suffix.lower()
    prefix = lowered[:-2] if lowered.endswith("hz") else lowered
    if prefix not in _SI_PREFIXES:
        raise ParameterError(f"Unknown frequency unit '{suffix}' (use Hz, kHz, MHz or GHz)")
    return number * _SI_PREFIXES[prefix]


# ----------------------------------------------------------------------------
# Field markers
# ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LinkedView:
    """A second, linked representation of a numeric parameter (e.g. NF ↔ Te).

    The inspector shows both editors; editing the view writes back through
    ``from_view``. ``to_view``/``from_view`` operate on SI values.
    """

    label: str
    unit: DisplayUnit
    to_view: Callable[[float], float]
    from_view: Callable[[float], float]
    decimals: int = 1
    step: float = 1.0
    description: str = ""


@dataclass(frozen=True, slots=True)
class Param:
    """Metadata of a numeric parameter. ``minimum``/``maximum`` are in SI units."""

    label: str
    unit: DisplayUnit
    minimum: float
    maximum: float
    step: float = 0.1
    """Spin-box step in display units."""
    decimals: int = 2
    """Displayed decimals in display units."""
    group: str = "Parameters"
    description: str = ""
    log_scale: bool = False
    """Hint for slider mapping (frequencies, bandwidths)."""
    linked: LinkedView | None = None
    integer: bool = False
    auto_prefix: bool = False
    """Frequency-like value: display with the most readable SI prefix (``unit`` = Hz)."""

    def contains(self, value: float) -> bool:
        return self.minimum <= value <= self.maximum

    def display_unit(self, si_value: float) -> DisplayUnit:
        return auto_frequency_unit(si_value) if self.auto_prefix else self.unit

    def parse(self, text: str, reference_si: float | None = None) -> float:
        """Parse user input into an SI value and check it against the declared range.

        Frequency-like parameters accept SI prefixes; a bare number is read in the unit
        currently displayed for ``reference_si``.

        Raises:
            ParameterError: for malformed input or a value outside the valid range.
        """
        if self.auto_prefix:
            unit = self.display_unit(reference_si) if reference_si is not None else self.unit
            value = parse_frequency(text, unit)
        else:
            value = parse_in_unit(text, self.unit)
        if self.integer:
            value = float(round(value))
        if not self.contains(value):
            raise ParameterError(
                f"{self.label} must be between {self.format(self.minimum)} and {self.format(self.maximum)}"
            )
        return value

    def format(self, si_value: float, *, with_unit: bool = True) -> str:
        if self.auto_prefix:
            text = format_frequency(si_value, self.decimals)
            return text if with_unit else text.split(" ")[0]
        text = format_number(self.unit.to_display(si_value), 0 if self.integer else self.decimals)
        return f"{text} {self.unit.symbol}".rstrip() if with_unit else text


@dataclass(frozen=True, slots=True)
class Choice:
    """Metadata of an enumerated parameter (rendered as a combo box)."""

    label: str
    group: str = "Parameters"
    description: str = ""
    labels: tuple[tuple[str, str], ...] = ()
    """Optional ``(enum value, display label)`` pairs; defaults to the enum values."""


@dataclass(frozen=True, slots=True)
class ParamField:
    """Resolved description of one parameter of a params model."""

    name: str
    spec: Param | Choice
    default: Any
    enum_type: type[Enum] | None = None

    @property
    def label(self) -> str:
        return self.spec.label

    @property
    def group(self) -> str:
        return self.spec.group


# ----------------------------------------------------------------------------
# Base model
# ----------------------------------------------------------------------------


class ParameterError(ValueError):
    """Raised when a parameter value is rejected; carries a user-facing message."""


class ComponentParams(BaseModel):
    """Immutable, validated parameter set of a component instance."""

    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    @model_validator(mode="after")
    def _check_declared_ranges(self) -> Self:
        for field in param_fields(type(self)):
            if isinstance(field.spec, Param):
                value = float(getattr(self, field.name))
                if not field.spec.contains(value):
                    lo = field.spec.format(field.spec.minimum)
                    hi = field.spec.format(field.spec.maximum)
                    raise ValueError(f"{field.spec.label} must be between {lo} and {hi}")
        return self

    @classmethod
    def fields(cls) -> tuple[ParamField, ...]:
        return param_fields(cls)

    @classmethod
    def field(cls, name: str) -> ParamField:
        for field in param_fields(cls):
            if field.name == name:
                return field
        raise KeyError(f"{cls.__name__} has no parameter '{name}'")

    def with_value(self, name: str, value: Any) -> Self:
        """Return a copy with one parameter changed, fully re-validated.

        Raises:
            ParameterError: with a readable message if the value is rejected.
        """
        data = self.model_dump()
        if name not in data:
            raise ParameterError(f"Unknown parameter '{name}'")
        data[name] = value
        return type(self).validated(data)

    def with_values(self, **values: Any) -> Self:
        data = self.model_dump()
        unknown = set(values) - set(data)
        if unknown:
            raise ParameterError(f"Unknown parameter(s): {', '.join(sorted(unknown))}")
        data.update(values)
        return type(self).validated(data)

    @classmethod
    def validated(cls, data: dict[str, Any]) -> Self:
        """Validate a mapping, converting Pydantic errors into :class:`ParameterError`."""
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            messages = []
            for error in exc.errors():
                message = str(error.get("msg", "invalid value"))
                messages.append(message.removeprefix("Value error, "))
            raise ParameterError("; ".join(messages)) from exc

    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


@cache
def param_fields(model: type[ComponentParams]) -> tuple[ParamField, ...]:
    """Collect the parameter markers of a params model (cached per class)."""
    result: list[ParamField] = []
    for name, info in model.model_fields.items():
        spec = next((m for m in info.metadata if isinstance(m, (Param, Choice))), None)
        if spec is None:
            continue
        enum_type = info.annotation if isinstance(info.annotation, type) and issubclass(info.annotation, Enum) else None
        result.append(ParamField(name=name, spec=spec, default=info.default, enum_type=enum_type))
    return tuple(result)


class NoParams(ComponentParams):
    """Parameter model for components without configurable parameters."""


# ----------------------------------------------------------------------------
# Shared parameter vocabulary (one definition per physical meaning)
# ----------------------------------------------------------------------------

NOISE_TEMPERATURE_VIEW = LinkedView(
    label="Noise Temperature",
    unit=KELVIN,
    to_view=lambda nf_db: float(units.noise_figure_to_temperature(nf_db)),
    from_view=lambda te_k: float(units.temperature_to_noise_figure(max(te_k, 0.0))),
    decimals=1,
    step=1.0,
    description="Equivalent input noise temperature Te = (10^(NF/10) − 1)·290 K.",
)

GROUP_GAIN = "Gain & Noise"
GROUP_FREQUENCY = "Frequency"
GROUP_THERMAL = "Thermal"
GROUP_LINEARITY = "Linearity"
GROUP_SIGNAL = "Received Signal"
GROUP_GEOMETRY = "Line"

GainDb = Annotated[
    float,
    Param("Gain", DB, -30.0, 70.0, step=0.5, decimals=2, group=GROUP_GAIN, description="Available power gain."),
]
NoiseFigureDb = Annotated[
    float,
    Param(
        "Noise Figure",
        DB,
        0.0,
        30.0,
        step=0.05,
        decimals=2,
        group=GROUP_GAIN,
        linked=NOISE_TEMPERATURE_VIEW,
        description="Spot noise figure referred to T0 = 290 K.",
    ),
]
PhysicalTemperatureK = Annotated[
    float,
    Param(
        "Physical Temperature",
        KELVIN,
        0.0,
        1000.0,
        step=5.0,
        decimals=1,
        group=GROUP_THERMAL,
        description="Physical temperature of the lossy element. Thermal noise added: (L − 1)·T_phys.",
    ),
]
OperatingFrequencyHz = Annotated[
    float,
    Param("Operating Frequency", HZ, 1e5, 300e9, decimals=3, auto_prefix=True, group=GROUP_FREQUENCY,
          log_scale=True, description="Centre of the device's specified operating band."),
]
OperatingBandwidthHz = Annotated[
    float,
    Param("Operating Bandwidth", HZ, 1e4, 200e9, decimals=1, auto_prefix=True, group=GROUP_FREQUENCY,
          log_scale=True, description="Width of the specified operating band. Gain rolls off outside it."),
]
OutputP1dbDbm = Annotated[
    float,
    Param("Output P1dB", DBM, -30.0, 60.0, step=0.5, decimals=1, group=GROUP_LINEARITY,
          description="Output 1 dB compression point. Used for compression warnings (non-linearity is not simulated)."),
]
