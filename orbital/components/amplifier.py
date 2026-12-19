"""Amplifiers: shared active two-port behaviour plus RF and IF amplifier types."""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar, TypeVar

from orbital.components.base import (
    SIGNAL_IN,
    SIGNAL_OUT,
    ComponentCategory,
    Finding,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import (
    ComponentParams,
    GainDb,
    NoiseFigureDb,
    OperatingBandwidthHz,
    OperatingFrequencyHz,
    OutputP1dbDbm,
)
from orbital.components.registry import component
from orbital.core import units
from orbital.core.formatting import format_frequency, format_number
from orbital.core.issues import Severity
from orbital.engine import responses
from orbital.engine.stage import ActiveStage, OperatingPoint, StageModel


class AmplifierParams(ComponentParams):
    """Parameters shared by every amplifier type (defaults overridden per type)."""

    gain_db: GainDb = 20.0
    noise_figure_db: NoiseFigureDb = 3.0
    frequency_hz: OperatingFrequencyHz = 11.7e9
    bandwidth_hz: OperatingBandwidthHz = 4e9
    output_p1db_dbm: OutputP1dbDbm = 15.0


A = TypeVar("A", bound=AmplifierParams)


class AmplifierDefinition(StageDefinition[A]):
    """Behaviour common to all amplifiers (not registered itself)."""

    category: ClassVar[ComponentCategory] = ComponentCategory.AMPLIFIERS
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)

    @staticmethod
    def operating_band(params: AmplifierParams) -> tuple[float, float]:
        low, high = responses.band_edges(params.frequency_hz, params.bandwidth_hz)
        return max(low, 0.0), high

    def stage_model(self, params: A, operating_point: OperatingPoint) -> StageModel:
        low, high = self.operating_band(params)
        return ActiveStage(
            gain_db=params.gain_db,
            noise_figure_db=params.noise_figure_db,
            band_low_hz=low,
            band_high_hz=high,
        )

    def operating_checks(self, params: A, operating_point: OperatingPoint, model: StageModel) -> Iterable[Finding]:
        f = operating_point.input_frequency_hz
        low, high = self.operating_band(params)
        if not low <= f <= high:
            reduction = params.gain_db - float(units.linear_to_db(model.gain_at(f)))
            yield Finding(
                Severity.WARNING,
                "AMP_OUT_OF_BAND",
                f"signal at {format_frequency(f)} is outside the operating band "
                f"{format_frequency(low)} – {format_frequency(high)} (gain reduced by {reduction:.1f} dB)",
                hint="Use 'Tune to Signal' or adjust the operating frequency.",
            )

    def output_p1db_dbm(self, params: A) -> float | None:
        return params.output_p1db_dbm

    def tune(self, params: A, frequency_hz: float) -> A:
        bandwidth = params.bandwidth_hz if params.bandwidth_hz < 2.0 * frequency_hz else 0.5 * frequency_hz
        return params.with_values(frequency_hz=frequency_hz, bandwidth_hz=bandwidth)

    def summary(self, params: A) -> tuple[tuple[str, str], ...]:
        return (
            ("G", f"{format_number(params.gain_db, 1)} dB"),
            ("NF", f"{format_number(params.noise_figure_db, 2)} dB"),
        )


class RfAmplifierParams(AmplifierParams):
    gain_db: GainDb = 20.0
    noise_figure_db: NoiseFigureDb = 2.5
    frequency_hz: OperatingFrequencyHz = 11.7e9
    bandwidth_hz: OperatingBandwidthHz = 4e9
    output_p1db_dbm: OutputP1dbDbm = 18.0


@component
class RfAmplifier(AmplifierDefinition[RfAmplifierParams]):
    type_id: ClassVar[str] = "amp.rf"
    display_name: ClassVar[str] = "RF Amplifier"
    short_name: ClassVar[str] = "RF Amp"
    description: ClassVar[str] = "General-purpose RF gain block for driving long feeders or mixers."
    label_prefix: ClassVar[str] = "AMP"
    symbol: ClassVar[str] = "amplifier"
    params_model = RfAmplifierParams
    keywords: ClassVar[tuple[str, ...]] = ("gain", "block", "driver", "rf")
    order: ClassVar[int] = 20


class IfAmplifierParams(AmplifierParams):
    gain_db: GainDb = 25.0
    noise_figure_db: NoiseFigureDb = 3.0
    frequency_hz: OperatingFrequencyHz = 1.55e9
    bandwidth_hz: OperatingBandwidthHz = 1.4e9
    output_p1db_dbm: OutputP1dbDbm = 15.0


@component
class IfAmplifier(AmplifierDefinition[IfAmplifierParams]):
    type_id: ClassVar[str] = "amp.if"
    display_name: ClassVar[str] = "IF Amplifier"
    short_name: ClassVar[str] = "IF Amp"
    description: ClassVar[str] = "Intermediate-frequency gain stage after a mixer."
    label_prefix: ClassVar[str] = "IFA"
    symbol: ClassVar[str] = "if_amplifier"
    params_model = IfAmplifierParams
    keywords: ClassVar[tuple[str, ...]] = ("gain", "if", "intermediate")
    order: ClassVar[int] = 30
