"""Measurement instruments: non-loading probes that tap a signal output."""

from __future__ import annotations

from typing import ClassVar

from orbital.components.base import (
    PROBE_IN,
    ComponentCategory,
    InstrumentKind,
    PortSpec,
    ProbeDefinition,
)
from orbital.components.params import NoParams
from orbital.components.registry import component


@component
class SpectrumAnalyzer(ProbeDefinition[NoParams]):
    type_id: ClassVar[str] = "inst.spectrum"
    display_name: ClassVar[str] = "Spectrum Analyzer"
    short_name: ClassVar[str] = "Analyzer"
    category: ClassVar[ComponentCategory] = ComponentCategory.INSTRUMENTS
    description: ClassVar[str] = "Non-loading probe: shows the spectrum at the tapped point in the Spectrum panel."
    label_prefix: ClassVar[str] = "SA"
    symbol: ClassVar[str] = "spectrum_analyzer"
    params_model = NoParams
    ports: ClassVar[tuple[PortSpec, ...]] = (PROBE_IN,)
    instrument: ClassVar[InstrumentKind] = InstrumentKind.SPECTRUM
    keywords: ClassVar[tuple[str, ...]] = ("probe", "spectrum", "measurement", "psd")
    order: ClassVar[int] = 10


@component
class PowerMeter(ProbeDefinition[NoParams]):
    type_id: ClassVar[str] = "inst.power"
    display_name: ClassVar[str] = "Power Meter"
    short_name: ClassVar[str] = "Meter"
    category: ClassVar[ComponentCategory] = ComponentCategory.INSTRUMENTS
    description: ClassVar[str] = "Non-loading probe: reads signal power, noise power and SNR at the tapped point."
    label_prefix: ClassVar[str] = "PM"
    symbol: ClassVar[str] = "power_meter"
    params_model = NoParams
    ports: ClassVar[tuple[PortSpec, ...]] = (PROBE_IN,)
    instrument: ClassVar[InstrumentKind] = InstrumentKind.POWER
    keywords: ClassVar[tuple[str, ...]] = ("probe", "power", "measurement", "snr", "level")
    order: ClassVar[int] = 20
