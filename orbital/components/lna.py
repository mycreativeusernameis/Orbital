"""Low-noise amplifier."""

from __future__ import annotations

from typing import ClassVar

from orbital.components.amplifier import AmplifierDefinition, AmplifierParams
from orbital.components.params import (
    GainDb,
    NoiseFigureDb,
    OperatingBandwidthHz,
    OperatingFrequencyHz,
    OutputP1dbDbm,
)
from orbital.components.registry import component


class LnaParams(AmplifierParams):
    gain_db: GainDb = 30.0
    noise_figure_db: NoiseFigureDb = 0.6
    frequency_hz: OperatingFrequencyHz = 11.7e9
    bandwidth_hz: OperatingBandwidthHz = 2e9
    output_p1db_dbm: OutputP1dbDbm = 10.0


@component
class LowNoiseAmplifier(AmplifierDefinition[LnaParams]):
    type_id: ClassVar[str] = "amp.lna"
    display_name: ClassVar[str] = "LNA"
    short_name: ClassVar[str] = "LNA"
    description: ClassVar[str] = "Low-noise amplifier: high gain up front masks the noise of later stages."
    label_prefix: ClassVar[str] = "LNA"
    symbol: ClassVar[str] = "lna"
    params_model = LnaParams
    keywords: ClassVar[tuple[str, ...]] = ("low noise", "lnb", "front-end", "preamplifier", "gain")
    order: ClassVar[int] = 10
    tags: ClassVar[frozenset[str]] = frozenset({"lna"})
