"""Fixed attenuator."""

from __future__ import annotations

from typing import Annotated, ClassVar

from orbital.components.base import (
    SIGNAL_IN,
    SIGNAL_OUT,
    ComponentCategory,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import DB, ComponentParams, Param, PhysicalTemperatureK
from orbital.components.registry import component
from orbital.core.formatting import format_number
from orbital.engine.stage import FlatLoss, OperatingPoint, StageModel


class AttenuatorParams(ComponentParams):
    attenuation_db: Annotated[
        float,
        Param("Attenuation", DB, 0.0, 60.0, step=0.5, decimals=2, group="Loss",
              description="Matched resistive attenuation (behaves like a lossy line at T_phys)."),
    ] = 6.0
    physical_temperature_k: PhysicalTemperatureK = 290.0


@component
class Attenuator(StageDefinition[AttenuatorParams]):
    type_id: ClassVar[str] = "passive.attenuator"
    display_name: ClassVar[str] = "Attenuator"
    short_name: ClassVar[str] = "Atten."
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Matched resistive pad: loss L adds (L − 1)·T_phys of noise."
    label_prefix: ClassVar[str] = "ATT"
    symbol: ClassVar[str] = "attenuator"
    params_model = AttenuatorParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)
    keywords: ClassVar[tuple[str, ...]] = ("pad", "loss", "resistive")
    order: ClassVar[int] = 40

    def stage_model(self, params: AttenuatorParams, operating_point: OperatingPoint) -> StageModel:
        return FlatLoss(physical_temperature_k=params.physical_temperature_k, loss_db=params.attenuation_db)

    def summary(self, params: AttenuatorParams) -> tuple[tuple[str, str], ...]:
        return (
            ("A", f"{format_number(params.attenuation_db, 1)} dB"),
            ("T", f"{format_number(params.physical_temperature_k, 0)} K"),
        )
