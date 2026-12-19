"""Receive antenna — the signal source of a receiver chain."""

from __future__ import annotations

from typing import Annotated, ClassVar

from orbital.components.base import (
    SIGNAL_OUT,
    ComponentCategory,
    PortSpec,
    SourceDefinition,
)
from orbital.components.params import DBI, DBM, GROUP_SIGNAL, HZ, KELVIN, ComponentParams, Param
from orbital.components.registry import component
from orbital.core.formatting import format_number
from orbital.engine.stage import SourceModel

GROUP_ANTENNA = "Antenna"


class AntennaParams(ComponentParams):
    gain_dbi: Annotated[
        float,
        Param("Antenna Gain", DBI, -10.0, 90.0, step=0.5, decimals=1, group=GROUP_ANTENNA,
              description="Gain toward the satellite. Adds to the incident signal power and sets G/T."),
    ] = 36.0
    noise_temperature_k: Annotated[
        float,
        Param("Antenna Noise Temperature", KELVIN, 1.0, 5000.0, step=1.0, decimals=1, group=GROUP_ANTENNA,
              description="Noise temperature at the antenna terminals (sky, ground spill-over). "
                          "Kept separate from the receiver-added noise temperature."),
    ] = 45.0
    signal_power_dbm: Annotated[
        float,
        Param("Input Signal Power", DBM, -250.0, 30.0, step=0.5, decimals=1, group=GROUP_SIGNAL,
              description="Power captured by an isotropic (0 dBi) aperture: EIRP − path loss − "
                          "atmospheric loss. The antenna gain is added on top."),
    ] = -124.0
    frequency_hz: Annotated[
        float,
        Param("Carrier Frequency", HZ, 1e6, 300e9, decimals=3, auto_prefix=True, group=GROUP_SIGNAL,
              log_scale=True, description="Centre frequency of the received carrier."),
    ] = 11.7e9
    bandwidth_hz: Annotated[
        float,
        Param("Channel Bandwidth", HZ, 1e3, 5e9, decimals=2, auto_prefix=True, group=GROUP_SIGNAL, log_scale=True,
              description="Noise-equivalent bandwidth of the received channel (≈ symbol rate). "
                          "Used for SNR and integrated noise power."),
    ] = 30e6


@component
class RxAntenna(SourceDefinition[AntennaParams]):
    type_id: ClassVar[str] = "antenna.rx"
    display_name: ClassVar[str] = "Rx Antenna"
    short_name: ClassVar[str] = "Antenna"
    category: ClassVar[ComponentCategory] = ComponentCategory.ANTENNAS
    description: ClassVar[str] = "Receive antenna: carrier source with gain and antenna noise temperature."
    label_prefix: ClassVar[str] = "ANT"
    symbol: ClassVar[str] = "antenna"
    params_model = AntennaParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_OUT,)
    keywords: ClassVar[tuple[str, ...]] = ("dish", "reflector", "feed", "source", "g/t", "sky")
    order: ClassVar[int] = 0

    def source_model(self, params: AntennaParams) -> SourceModel:
        return SourceModel(
            carrier_frequency_hz=params.frequency_hz,
            incident_power_dbm=params.signal_power_dbm,
            antenna_gain_dbi=params.gain_dbi,
            antenna_noise_temperature_k=params.noise_temperature_k,
            channel_bandwidth_hz=params.bandwidth_hz,
        )

    def summary(self, params: AntennaParams) -> tuple[tuple[str, str], ...]:
        return (
            ("G", f"{format_number(params.gain_dbi, 1)} dBi"),
            ("Ta", f"{format_number(params.noise_temperature_k, 0)} K"),
        )
