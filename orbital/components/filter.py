"""Band-pass filter (Butterworth response)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, ClassVar, Self

from pydantic import model_validator

from orbital.components.base import (
    SIGNAL_IN,
    SIGNAL_OUT,
    ComponentCategory,
    Finding,
    PortSpec,
    StageDefinition,
)
from orbital.components.params import (
    DB,
    GROUP_FREQUENCY,
    HZ,
    UNITLESS,
    ComponentParams,
    Param,
    PhysicalTemperatureK,
)
from orbital.components.registry import component
from orbital.core import units
from orbital.core.formatting import format_frequency, format_frequency_compact
from orbital.core.issues import Severity
from orbital.engine import responses
from orbital.engine.stage import ButterworthBandpass, OperatingPoint, StageModel

GROUP_RESPONSE = "Response"


class BandpassFilterParams(ComponentParams):
    center_frequency_hz: Annotated[
        float,
        Param("Center Frequency", HZ, 1e5, 300e9, decimals=3, auto_prefix=True, group=GROUP_FREQUENCY,
              log_scale=True, description="Arithmetic centre of the passband."),
    ] = 11.7e9
    bandwidth_hz: Annotated[
        float,
        Param("3 dB Bandwidth", HZ, 1e3, 100e9, decimals=2, auto_prefix=True, group=GROUP_FREQUENCY,
              log_scale=True, description="Passband width between the −3 dB edges."),
    ] = 500e6
    insertion_loss_db: Annotated[
        float,
        Param("Insertion Loss", DB, 0.0, 20.0, step=0.1, decimals=2, group=GROUP_RESPONSE,
              description="Loss at the passband centre."),
    ] = 0.8
    order: Annotated[
        int,
        Param("Order", UNITLESS, 1, 10, step=1, decimals=0, integer=True, group=GROUP_RESPONSE,
              description="Number of poles (low-pass prototype). Higher order → steeper skirts."),
    ] = 4
    physical_temperature_k: PhysicalTemperatureK = 290.0

    @model_validator(mode="after")
    def _check_band(self) -> Self:
        if self.bandwidth_hz >= 2.0 * self.center_frequency_hz:
            raise ValueError("3 dB Bandwidth must be smaller than twice the center frequency")
        return self


@component
class BandpassFilter(StageDefinition[BandpassFilterParams]):
    type_id: ClassVar[str] = "passive.bpf"
    display_name: ClassVar[str] = "Bandpass Filter"
    short_name: ClassVar[str] = "BPF"
    category: ClassVar[ComponentCategory] = ComponentCategory.PASSIVE
    description: ClassVar[str] = "Butterworth band-pass: selectivity, image rejection and noise bandwidth."
    label_prefix: ClassVar[str] = "BPF"
    symbol: ClassVar[str] = "bandpass"
    params_model = BandpassFilterParams
    ports: ClassVar[tuple[PortSpec, ...]] = (SIGNAL_IN, SIGNAL_OUT)
    keywords: ClassVar[tuple[str, ...]] = ("filter", "preselector", "image", "selectivity", "butterworth")
    order: ClassVar[int] = 30

    def stage_model(self, params: BandpassFilterParams, operating_point: OperatingPoint) -> StageModel:
        low, high = responses.band_edges(params.center_frequency_hz, params.bandwidth_hz)
        return ButterworthBandpass(
            physical_temperature_k=params.physical_temperature_k,
            low_edge_hz=low,
            high_edge_hz=high,
            order=params.order,
            insertion_loss_db=params.insertion_loss_db,
        )

    def operating_checks(
        self, params: BandpassFilterParams, operating_point: OperatingPoint, model: StageModel
    ) -> Iterable[Finding]:
        f = operating_point.input_frequency_hz
        low, high = responses.band_edges(params.center_frequency_hz, params.bandwidth_hz)
        if not low <= f <= high:
            selectivity = model.gain_at(f) / float(units.db_to_linear(-params.insertion_loss_db))
            rejection_db = -float(units.linear_to_db(selectivity))
            yield Finding(
                Severity.WARNING,
                "FILTER_OUT_OF_BAND",
                f"signal at {format_frequency(f)} is outside the passband "
                f"{format_frequency(low)} – {format_frequency(high)} ({rejection_db:.1f} dB rejection)",
                hint="Use 'Tune to Signal' or set the center frequency to the signal frequency.",
            )
        noise_bandwidth = model.noise_bandwidth_hz or params.bandwidth_hz
        if noise_bandwidth < operating_point.channel_bandwidth_hz:
            yield Finding(
                Severity.WARNING,
                "FILTER_TOO_NARROW",
                f"passband ({format_frequency(params.bandwidth_hz, 2)}) is narrower than the "
                f"{format_frequency(operating_point.channel_bandwidth_hz, 2)} channel; signal truncation "
                "is not modelled",
            )

    def tune(self, params: BandpassFilterParams, frequency_hz: float) -> BandpassFilterParams:
        bandwidth = params.bandwidth_hz if params.bandwidth_hz < 1.8 * frequency_hz else 0.2 * frequency_hz
        return params.with_values(center_frequency_hz=frequency_hz, bandwidth_hz=bandwidth)

    def summary(self, params: BandpassFilterParams) -> tuple[tuple[str, str], ...]:
        return (
            ("f₀", format_frequency_compact(params.center_frequency_hz, 4)),
            ("BW", format_frequency_compact(params.bandwidth_hz, 2)),
        )
