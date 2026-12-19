"""Local oscillator — drives a mixer's LO port."""

from __future__ import annotations

from typing import Annotated, ClassVar

from orbital.components.base import LO_OUT, ComponentCategory, LoSourceDefinition, PortSpec
from orbital.components.params import DBM, GROUP_FREQUENCY, HZ, ComponentParams, Param
from orbital.components.registry import component
from orbital.core.formatting import format_frequency_compact, format_number
from orbital.engine.stage import LoDrive


class LocalOscillatorParams(ComponentParams):
    frequency_hz: Annotated[
        float,
        Param("LO Frequency", HZ, 1e5, 300e9, decimals=4, auto_prefix=True, group=GROUP_FREQUENCY,
              log_scale=True, description="Output frequency delivered to the mixer LO port."),
    ] = 9.75e9
    output_power_dbm: Annotated[
        float,
        Param("Output Power", DBM, -30.0, 30.0, step=0.5, decimals=1, group="Output",
              description="LO power delivered to the mixer (compared with its required drive level)."),
    ] = 10.0


@component
class LocalOscillator(LoSourceDefinition[LocalOscillatorParams]):
    type_id: ClassVar[str] = "osc.lo"
    display_name: ClassVar[str] = "Local Oscillator"
    short_name: ClassVar[str] = "LO"
    category: ClassVar[ComponentCategory] = ComponentCategory.OSCILLATORS
    description: ClassVar[str] = "Synthesised LO feeding a mixer. Sets the IF: f_IF = |f_RF − f_LO|."
    label_prefix: ClassVar[str] = "LO"
    symbol: ClassVar[str] = "oscillator"
    params_model = LocalOscillatorParams
    ports: ClassVar[tuple[PortSpec, ...]] = (LO_OUT,)
    keywords: ClassVar[tuple[str, ...]] = ("synthesizer", "pll", "vco", "dro", "lo")
    order: ClassVar[int] = 10

    def lo_drive(self, params: LocalOscillatorParams, node_id: str) -> LoDrive:
        return LoDrive(frequency_hz=params.frequency_hz, power_dbm=params.output_power_dbm, source_id=node_id)

    def summary(self, params: LocalOscillatorParams) -> tuple[tuple[str, str], ...]:
        return (
            ("f", format_frequency_compact(params.frequency_hz, 4)),
            ("P", f"{format_number(params.output_power_dbm, 1, signed=True)} dBm"),
        )
