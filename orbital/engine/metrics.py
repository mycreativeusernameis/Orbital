"""Stage-by-stage KPIs and system figures of merit of a receiver chain.

Given the source and the ordered stage models of one chain, this module evaluates the
spot-frequency cascade (at the carrier) and derives every reported quantity:

=========================  ===========================================================
Quantity                   Definition
=========================  ===========================================================
Composite NF / F           Friis cascade of all stages (:mod:`orbital.engine.noise`)
Receiver Te                (F_total − 1)·T0
System noise temperature   T_sys = T_ant + Te_receiver (at the antenna terminals)
Total gain                 Π G_k
G/T                        G_ant[dBi] − 10·log10(T_sys)
Noise bandwidth B          min(channel bandwidth, narrowest band-limiting stage ENBW)
Input SNR                  S_ant / (k·T_ant·B)
Output SNR                 S_ant·G / (k·T_sys·B·G) = S_ant / (k·T_sys·B)
C/N0                       S_ant / (k·T_sys)  [dB-Hz]
Noise density / power      k·T_sys·G [W/Hz] and k·T_sys·B·G [W] at each stage output
=========================  ===========================================================
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from orbital.components.base import ComponentDefinition, StageDefinition
from orbital.core import units
from orbital.core.formatting import format_frequency
from orbital.core.units import BOLTZMANN_J_PER_K, REFERENCE_TEMPERATURE_K
from orbital.engine import noise
from orbital.engine.results import (
    ChainResult,
    FrequencyConversion,
    SourceResult,
    StageResult,
    SystemKpis,
)
from orbital.engine.stage import ConversionMode, ConverterStage, OperatingPoint, SourceModel, StageKind, StageModel
from orbital.topology.graph import Node


@dataclass(frozen=True, slots=True)
class EvaluatedStage:
    """A stage placed in a chain by the solver, with its operating point and model."""

    node: Node
    definition: StageDefinition
    model: StageModel
    operating_point: OperatingPoint


def _dbm(power_w: float) -> float:
    return float(units.watts_to_dbm(power_w))


def build_source_result(node: Node, model: SourceModel) -> SourceResult:
    noise_w = units.thermal_noise_power_w(model.antenna_noise_temperature_k, model.channel_bandwidth_hz)
    signal_w = model.carrier_power_w
    return SourceResult(
        node_id=node.id,
        label=node.label,
        model=model,
        frequency_hz=model.carrier_frequency_hz,
        incident_power_dbm=model.incident_power_dbm,
        signal_power_dbm=model.carrier_power_dbm,
        antenna_gain_dbi=model.antenna_gain_dbi,
        antenna_temperature_k=model.antenna_noise_temperature_k,
        channel_bandwidth_hz=model.channel_bandwidth_hz,
        noise_power_dbm=_dbm(noise_w),
        snr_db=noise.snr_db(signal_w, noise_w),
    )


def _image_rejection_db(stages: Sequence[EvaluatedStage], converter_index: int, image_hz: float) -> float | None:
    """Attenuation of the image band relative to the wanted band, ahead of a converter.

    The image frequency at the converter input is mapped back through the preceding
    stages (inverting earlier conversions) and the cumulative gains compared.
    """
    if image_hz <= 0.0:
        return None
    gain_signal = 1.0
    gain_image = 1.0
    f_image = np.array([image_hz])
    for stage in reversed(stages[:converter_index]):
        f_image = stage.model.input_frequency(f_image)
        if f_image[0] <= 0.0:
            return None
        gain_image *= float(stage.model.gain(f_image)[0])
        gain_signal *= stage.model.gain_at(stage.operating_point.input_frequency_hz)
    return float(units.linear_to_db(gain_signal / gain_image))


def describe_architecture(stages: Sequence[EvaluatedStage]) -> str:
    conversions = sum(1 for s in stages if s.model.kind is StageKind.CONVERTER)
    names = {
        0: "Direct RF receiver",
        1: "Single-conversion superheterodyne",
        2: "Dual-conversion superheterodyne",
        3: "Triple-conversion superheterodyne",
    }
    base = names.get(conversions, f"{conversions}-conversion superheterodyne")
    front_end: list[ComponentDefinition] = []
    for stage in stages:
        if stage.model.kind is StageKind.CONVERTER:
            break
        front_end.append(stage.definition)
    has_lna = any("lna" in definition.tags for definition in front_end)
    return f"{base} · {'LNA front-end' if has_lna else 'no LNA'}"


def evaluate_chain(
    source_node: Node,
    source_model: SourceModel,
    stages: Sequence[EvaluatedStage],
    *,
    complete: bool,
    interrupted_at: str | None,
    connection_ids: Sequence[str],
    lo_connection_ids: Sequence[str],
    reference_k: float = REFERENCE_TEMPERATURE_K,
) -> ChainResult:
    source = build_source_result(source_node, source_model)

    # ---- noise bandwidth: channel, limited by the narrowest band-limiting stage
    bandwidth = source_model.channel_bandwidth_hz
    limiter: str | None = None
    for stage in stages:
        enbw = stage.model.noise_bandwidth_hz
        if enbw is not None and enbw < bandwidth:
            bandwidth, limiter = enbw, stage.node.id

    # ---- spot-frequency cascade at the carrier
    gains = [s.model.gain_at(s.operating_point.input_frequency_hz) for s in stages]
    temperatures = [s.model.noise_temperature_at(s.operating_point.input_frequency_hz) for s in stages]
    factors = [float(units.temperature_to_noise_factor(t, reference_k)) for t in temperatures]
    cascade = noise.friis_cascade(factors, gains, reference_k)

    antenna_k = source_model.antenna_noise_temperature_k
    receiver_k = cascade[-1].cumulative_noise_temperature_k if cascade else 0.0
    system_k = noise.system_noise_temperature(antenna_k, receiver_k)
    signal_in_w = source_model.carrier_power_w

    # ---- per-stage results
    results: list[StageResult] = []
    conversions: list[FrequencyConversion] = []
    for index, (stage, gain, te, point) in enumerate(zip(stages, gains, temperatures, cascade, strict=True)):
        f_in = stage.operating_point.input_frequency_hz
        f_out = stage.model.output_frequency_at(f_in)
        t_sys_here = antenna_k + point.cumulative_noise_temperature_k
        g_cum = point.cumulative_gain_linear
        signal_w = signal_in_w * g_cum
        noise_w = BOLTZMANN_J_PER_K * t_sys_here * bandwidth * g_cum
        lo = stage.operating_point.lo
        image_hz = image_rejection = None
        if isinstance(stage.model, ConverterStage):
            image_hz = stage.model.image_frequency(f_in)
            image_rejection = _image_rejection_db(stages, index, image_hz)
            if stage.model.mode is ConversionMode.SUM:
                injection = "sum"
            else:
                injection = "high-side" if stage.model.high_side_injection else "low-side"
            conversions.append(
                FrequencyConversion(
                    node_id=stage.node.id,
                    label=stage.node.label,
                    rf_hz=f_in,
                    lo_hz=stage.model.lo_frequency_hz,
                    if_hz=f_out,
                    image_hz=image_hz if image_hz > 0 else None,
                    injection=injection,
                    image_rejection_db=image_rejection,
                )
            )
        results.append(
            StageResult(
                index=index + 1,
                node_id=stage.node.id,
                label=stage.node.label,
                type_id=stage.node.type_id,
                kind=stage.model.kind,
                model=stage.model,
                input_frequency_hz=f_in,
                output_frequency_hz=f_out,
                gain_db=float(units.linear_to_db(gain)),
                noise_figure_db=float(units.temperature_to_noise_figure(te, reference_k)),
                noise_temperature_k=te,
                cumulative_gain_db=point.cumulative_gain_db,
                cumulative_noise_figure_db=point.cumulative_noise_figure_db,
                cumulative_noise_temperature_k=point.cumulative_noise_temperature_k,
                contribution_k=point.contribution_k,
                contribution_fraction=point.contribution_k / system_k,
                signal_power_dbm=_dbm(signal_w),
                noise_power_dbm=_dbm(noise_w),
                snr_db=noise.snr_db(signal_w, noise_w),
                noise_density_dbm_hz=_dbm(BOLTZMANN_J_PER_K * t_sys_here * g_cum),
                lo_frequency_hz=lo.frequency_hz if lo else None,
                lo_source_id=lo.source_id if lo else None,
                image_frequency_hz=image_hz if image_hz and image_hz > 0 else None,
                image_rejection_db=image_rejection,
                passband_hz=stage.model.passband_hz,
                output_p1db_dbm=stage.definition.output_p1db_dbm(stage.node.params),
            )
        )

    # ---- system KPIs
    total_gain = cascade[-1].cumulative_gain_linear if cascade else 1.0
    total_factor = cascade[-1].cumulative_noise_factor if cascade else 1.0
    input_noise_w = BOLTZMANN_J_PER_K * system_k * bandwidth
    antenna_noise_w = BOLTZMANN_J_PER_K * antenna_k * bandwidth
    # The dominant contributor is the receiver stage adding the most noise; the
    # antenna's own temperature is reported separately (it is not a design choice).
    contributions = [(r.node_id, r.label, r.contribution_k) for r in results] or [
        (source_node.id, source_node.label, antenna_k)
    ]
    dominant_id, dominant_label, dominant_k = max(contributions, key=lambda item: item[2])
    output_snr = noise.snr_db(signal_in_w, input_noise_w)
    input_snr = noise.snr_db(signal_in_w, antenna_noise_w)
    kpis = SystemKpis(
        composite_noise_factor=total_factor,
        composite_noise_figure_db=float(units.noise_factor_to_figure(total_factor)),
        receiver_noise_temperature_k=receiver_k,
        antenna_noise_temperature_k=antenna_k,
        system_noise_temperature_k=system_k,
        total_gain_db=float(units.linear_to_db(total_gain)),
        antenna_gain_dbi=source_model.antenna_gain_dbi,
        g_over_t_db_k=noise.g_over_t_db(source_model.antenna_gain_dbi, system_k),
        input_signal_power_dbm=source_model.carrier_power_dbm,
        output_signal_power_dbm=_dbm(signal_in_w * total_gain),
        input_snr_db=input_snr,
        output_snr_db=output_snr,
        snr_degradation_db=input_snr - output_snr,
        noise_bandwidth_hz=bandwidth,
        input_noise_power_dbm=_dbm(input_noise_w),
        output_noise_power_dbm=_dbm(input_noise_w * total_gain),
        input_noise_density_dbm_hz=_dbm(BOLTZMANN_J_PER_K * system_k),
        output_noise_density_dbm_hz=_dbm(BOLTZMANN_J_PER_K * system_k * total_gain),
        carrier_to_noise_density_db_hz=float(units.linear_to_db(signal_in_w / (BOLTZMANN_J_PER_K * system_k))),
        output_frequency_hz=results[-1].output_frequency_hz if results else source.frequency_hz,
        dominant_contributor_id=dominant_id,
        dominant_contributor_label=dominant_label,
        dominant_contribution_fraction=dominant_k / system_k,
    )
    return ChainResult(
        source=source,
        stages=tuple(results),
        kpis=kpis,
        complete=complete,
        interrupted_at=interrupted_at,
        connection_ids=tuple(connection_ids),
        lo_connection_ids=tuple(lo_connection_ids),
        noise_bandwidth_hz=bandwidth,
        bandwidth_limiter_id=limiter,
        conversions=tuple(conversions),
        architecture=describe_architecture(stages),
    )


def frequency_plan_text(chain: ChainResult) -> str:
    """``"11.700 GHz → 1.950 GHz → 70.000 MHz"``."""
    return " → ".join(format_frequency(f) for f in chain.frequency_plan)
