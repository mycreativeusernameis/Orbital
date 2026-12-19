"""Passive transmission elements: lumped cable and distributed lossy line."""

from __future__ import annotations

from typing import Annotated, ClassVar

from orbital.components.base import (
    SIGNAL_IN,
    SIGNAL_OUT,
    ComponentCategory,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import (
    DB,
    DB_PER_METER,
    GROUP_GEOMETRY,
    HZ,
    METER,
    ComponentParams,
    Param,
    PhysicalTemperatureK,
)
from orbital.components.registry import component
from orbital.core.formatting import format_number
from orbital.engine.stage import FlatLoss, OperatingPoint, SkinEffectLine, StageModel

GROUP_LOSS = "Loss"


class CableParams(ComponentParams):
    loss_db: Annotated[
        float,
        Param("Insertion Loss", DB, 0.0, 60.0, step=0.1, decimals=2, group=GROUP_LOSS,
              description="Total insertion loss of the run at the operating frequency."),
    ] = 2.0
    physical_temperature_k: PhysicalTemperatureK = 290.0


@component
class Cable(StageDefinition[CableParams]):
    type_id: ClassVar[str] = "passive.cable"
    display_name: ClassVar[str] = "Cable"
    short_name: ClassVar[str] = "Cable"
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Coax or waveguide run with flat insertion loss and thermal noise (L − 1)·T_phys."
    label_prefix: ClassVar[str] = "CBL"
    symbol: ClassVar[str] = "cable"
    params_model = CableParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)
    keywords: ClassVar[tuple[str, ...]] = ("coax", "waveguide", "feeder", "loss", "ifl")
    order: ClassVar[int] = 10

    def stage_model(self, params: CableParams, operating_point: OperatingPoint) -> StageModel:
        return FlatLoss(physical_temperature_k=params.physical_temperature_k, loss_db=params.loss_db)

    def summary(self, params: CableParams) -> tuple[tuple[str, str], ...]:
        return (
            ("L", f"{format_number(params.loss_db, 2)} dB"),
            ("T", f"{format_number(params.physical_temperature_k, 0)} K"),
        )


class TransmissionLineParams(ComponentParams):
    length_m: Annotated[
        float,
        Param("Length", METER, 0.0, 2000.0, step=0.1, decimals=2, group=GROUP_GEOMETRY,
              description="Physical length of the line."),
    ] = 1.5
    attenuation_db_per_m: Annotated[
        float,
        Param("Attenuation", DB_PER_METER, 0.0, 20.0, step=0.01, decimals=3, group=GROUP_GEOMETRY,
              description="Attenuation per metre at the reference frequency."),
    ] = 0.35
    reference_frequency_hz: Annotated[
        float,
        Param("Reference Frequency", HZ, 1e6, 300e9, decimals=3, auto_prefix=True, group=GROUP_GEOMETRY,
              log_scale=True,
              description="Frequency at which the attenuation is specified. Loss scales with √f (skin effect)."),
    ] = 10e9
    physical_temperature_k: PhysicalTemperatureK = 290.0


@component
class LossyTransmissionLine(StageDefinition[TransmissionLineParams]):
    type_id: ClassVar[str] = "passive.tline"
    display_name: ClassVar[str] = "Lossy Transmission Line"
    short_name: ClassVar[str] = "T-Line"
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Distributed line: loss = length × α, scaling with √f (conductor loss)."
    label_prefix: ClassVar[str] = "TL"
    symbol: ClassVar[str] = "tline"
    params_model = TransmissionLineParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)
    keywords: ClassVar[tuple[str, ...]] = ("line", "skin", "coax", "waveguide", "distributed", "feeder")
    order: ClassVar[int] = 20

    def stage_model(self, params: TransmissionLineParams, operating_point: OperatingPoint) -> StageModel:
        return SkinEffectLine(
            physical_temperature_k=params.physical_temperature_k,
            loss_at_reference_db=params.length_m * params.attenuation_db_per_m,
            reference_frequency_hz=params.reference_frequency_hz,
        )

    def summary(self, params: TransmissionLineParams) -> tuple[tuple[str, str], ...]:
        return (
            ("ℓ", f"{format_number(params.length_m, 2)} m"),
            ("α", f"{format_number(params.attenuation_db_per_m, 3)} dB/m"),
        )
