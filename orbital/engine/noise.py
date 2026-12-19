"""Cascaded noise analysis (Friis) and system-level noise relations.

Friis' formula for the noise factor of ``n`` cascaded two-ports::

    F_total = F1 + (F2 − 1)/G1 + (F3 − 1)/(G1·G2) + … + (Fn − 1)/(G1·…·G(n−1))

Equivalently in temperatures (``Te = (F − 1)·T0``)::

    Te_total = Te1 + Te2/G1 + Te3/(G1·G2) + …

The term ``Te_k / (G1·…·G(k−1))`` is the stage's *input-referred contribution*; the
contributions plus the antenna temperature sum to the system noise temperature::

    T_sys = T_ant + Te_total

Only the noise-factor form is implemented (single source of truth); temperatures are
derived from it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from orbital.core import units
from orbital.core.errors import UnitError
from orbital.core.units import REFERENCE_TEMPERATURE_K


@dataclass(frozen=True, slots=True)
class CascadePoint:
    """Cascade state at the output of stage *k*, referred to the cascade input."""

    cumulative_gain_linear: float
    """G1·…·Gk."""
    cumulative_noise_factor: float
    """F of stages 1…k (Friis)."""
    cumulative_noise_temperature_k: float
    """(F_cum − 1)·T0."""
    contribution_k: float
    """This stage's input-referred noise temperature: Te_k / (G1·…·G(k−1))."""

    @property
    def cumulative_gain_db(self) -> float:
        return float(units.linear_to_db(self.cumulative_gain_linear))

    @property
    def cumulative_noise_figure_db(self) -> float:
        return float(units.noise_factor_to_figure(self.cumulative_noise_factor))


def friis_cascade(
    noise_factors: Sequence[float],
    gains_linear: Sequence[float],
    reference_k: float = REFERENCE_TEMPERATURE_K,
) -> list[CascadePoint]:
    """Evaluate Friis' formula stage by stage.

    Args:
        noise_factors: Linear noise factors ``F_k ≥ 1`` of each stage.
        gains_linear: Linear available gains ``G_k > 0`` of each stage.
        reference_k: Reference temperature T0 of the noise factors.

    Returns:
        One :class:`CascadePoint` per stage, in order.
    """
    if len(noise_factors) != len(gains_linear):
        raise ValueError("noise_factors and gains_linear must have the same length")
    points: list[CascadePoint] = []
    total_factor = 1.0
    gain_before = 1.0
    for index, (factor, gain) in enumerate(zip(noise_factors, gains_linear, strict=True)):
        if factor < 1.0 - 1e-12:
            raise UnitError(f"Stage {index + 1}: noise factor must be ≥ 1 (got {factor})")
        if gain <= 0.0:
            raise UnitError(f"Stage {index + 1}: gain must be > 0 (got {gain})")
        excess = max(factor - 1.0, 0.0) / gain_before
        total_factor = factor if index == 0 else total_factor + excess
        gain_before *= gain
        points.append(
            CascadePoint(
                cumulative_gain_linear=gain_before,
                cumulative_noise_factor=total_factor,
                cumulative_noise_temperature_k=(total_factor - 1.0) * reference_k,
                contribution_k=excess * reference_k,
            )
        )
    return points


def cascade_noise_factor(noise_factors: Sequence[float], gains_linear: Sequence[float]) -> float:
    """Total noise factor of a cascade (``1.0`` for an empty cascade)."""
    points = friis_cascade(noise_factors, gains_linear)
    return points[-1].cumulative_noise_factor if points else 1.0


def system_noise_temperature(antenna_temperature_k: float, receiver_temperature_k: float) -> float:
    """``T_sys = T_ant + Te_receiver`` — both referred to the antenna terminals."""
    if antenna_temperature_k < 0 or receiver_temperature_k < 0:
        raise UnitError("Noise temperatures must be ≥ 0 K")
    return antenna_temperature_k + receiver_temperature_k


def g_over_t_db(antenna_gain_dbi: float, system_temperature_k: float) -> float:
    """Figure of merit ``G/T = G_ant[dBi] − 10·log10(T_sys)`` in dB/K."""
    return antenna_gain_dbi - float(units.linear_to_db(system_temperature_k))


def snr_db(signal_power_w: float, noise_power_w: float) -> float:
    """Signal-to-noise ratio in dB."""
    return float(units.linear_to_db(signal_power_w / noise_power_w))
