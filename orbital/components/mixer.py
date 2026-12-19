"""Mixer (frequency converter with an LO dependency)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, ClassVar

from orbital.components.base import (
    LO_IN,
    ComponentCategory,
    Finding,
    PortDirection,
    PortKind,
    PortSide,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import (
    DB,
    DBM,
    GROUP_FREQUENCY,
    GROUP_GAIN,
    Choice,
    ComponentParams,
    NoiseFigureDb,
    OutputP1dbDbm,
    Param,
)
from orbital.components.registry import component
from orbital.core.formatting import format_frequency, format_number
from orbital.core.issues import Severity
from orbital.engine.stage import ConversionMode, ConverterStage, OperatingPoint, StageModel

GROUP_LO = "Local Oscillator"

MIXER_RF_IN = PortSpec("in", "RF", PortDirection.INPUT, PortKind.SIGNAL, PortSide.LEFT)
MIXER_IF_OUT = PortSpec("out", "IF", PortDirection.OUTPUT, PortKind.SIGNAL, PortSide.RIGHT)

LO_UNDERDRIVE_TOLERANCE_DB = 3.0
LO_OVERDRIVE_TOLERANCE_DB = 6.0


class MixerParams(ComponentParams):
    conversion_gain_db: Annotated[
        float,
        Param("Conversion Gain", DB, -30.0, 30.0, step=0.5, decimals=2, group=GROUP_GAIN,
              description="Negative values denote conversion loss (passive diode mixers: −5 … −9 dB)."),
    ] = -7.0
    noise_figure_db: NoiseFigureDb = 7.5
    mode: Annotated[
        ConversionMode,
        Choice("Output Product", group=GROUP_FREQUENCY,
               description="Mixing product selected at the IF port.",
               labels=(("difference", "Difference  |f_RF − f_LO|"), ("sum", "Sum  f_RF + f_LO"))),
    ] = ConversionMode.DIFFERENCE
    required_lo_power_dbm: Annotated[
        float,
        Param("LO Drive Level", DBM, -20.0, 30.0, step=0.5, decimals=1, group=GROUP_LO,
              description="Nominal LO power required at the LO port (e.g. +7 dBm for a Level-7 mixer)."),
    ] = 7.0
    output_p1db_dbm: OutputP1dbDbm = 1.0


@component
class Mixer(StageDefinition[MixerParams]):
    type_id: ClassVar[str] = "conv.mixer"
    display_name: ClassVar[str] = "Mixer"
    short_name: ClassVar[str] = "Mixer"
    category: ClassVar[ComponentCategory] = ComponentCategory.FREQUENCY_CONVERSION
    description: ClassVar[str] = "Frequency converter: f_IF = |f_RF − f_LO|. Requires a Local Oscillator."
    label_prefix: ClassVar[str] = "MIX"
    symbol: ClassVar[str] = "mixer"
    params_model = MixerParams
    ports: ClassVar[tuple[PortSpec, ...]] = (MIXER_RF_IN, MIXER_IF_OUT, LO_IN)
    keywords: ClassVar[tuple[str, ...]] = ("downconverter", "converter", "heterodyne", "if", "lo")
    order: ClassVar[int] = 10

    def stage_model(self, params: MixerParams, operating_point: OperatingPoint) -> StageModel:
        lo = operating_point.lo
        if lo is None:
            raise ValueError("no local oscillator drives the LO port")
        f_rf = operating_point.input_frequency_hz
        if params.mode is ConversionMode.DIFFERENCE and abs(f_rf - lo.frequency_hz) < 1.0:
            raise ValueError(
                f"RF and LO frequencies coincide ({format_frequency(f_rf)}): the IF would be at DC"
            )
        return ConverterStage(
            conversion_gain_db=params.conversion_gain_db,
            noise_figure_db=params.noise_figure_db,
            lo_frequency_hz=lo.frequency_hz,
            mode=params.mode,
            high_side_injection=lo.frequency_hz > f_rf,
        )

    def operating_checks(
        self, params: MixerParams, operating_point: OperatingPoint, model: StageModel
    ) -> Iterable[Finding]:
        lo = operating_point.lo
        if lo is None:
            return
        shortfall = params.required_lo_power_dbm - lo.power_dbm
        if shortfall > LO_UNDERDRIVE_TOLERANCE_DB:
            yield Finding(
                Severity.WARNING,
                "MIXER_LO_UNDERDRIVE",
                f"LO drive {format_number(lo.power_dbm, 1, signed=True)} dBm is {shortfall:.1f} dB below the "
                f"required {format_number(params.required_lo_power_dbm, 1, signed=True)} dBm; real conversion "
                "loss and noise figure would degrade (not modelled)",
                hint="Raise the oscillator output power or lower the mixer's LO drive level.",
            )
        elif -shortfall > LO_OVERDRIVE_TOLERANCE_DB:
            yield Finding(
                Severity.INFO,
                "MIXER_LO_OVERDRIVE",
                f"LO drive exceeds the required level by {-shortfall:.1f} dB",
            )
        f_if = model.output_frequency_at(operating_point.input_frequency_hz)
        if f_if < 0.5 * operating_point.channel_bandwidth_hz:
            yield Finding(
                Severity.WARNING,
                "MIXER_IF_TOO_LOW",
                f"IF of {format_frequency(f_if)} is below half the channel bandwidth; the channel "
                "folds around DC",
                hint="Choose an LO frequency further away from the RF carrier.",
            )

    def output_p1db_dbm(self, params: MixerParams) -> float | None:
        return params.output_p1db_dbm

    def summary(self, params: MixerParams) -> tuple[tuple[str, str], ...]:
        return (
            ("Gc", f"{format_number(params.conversion_gain_db, 1)} dB"),
            ("NF", f"{format_number(params.noise_figure_db, 2)} dB"),
        )
