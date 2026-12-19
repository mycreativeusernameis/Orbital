"""Frequency responses (power transfer functions |H(f)|²) used by stage models.

All functions are vectorised over NumPy arrays of frequencies in hertz and return
*linear power* ratios in ``[0, 1]``.
"""

from __future__ import annotations

import math

import numpy as np

from orbital.core.units import FloatArray

_MIN_FREQUENCY_HZ = 1e-3  # guards the f0/f term at DC
_MAX_NORMALISED = 1e15
"""Clamp for |Ω| so that |Ω|^(2n) stays finite for n ≤ 10 (avoids overflow warnings
without the cost of ``np.errstate``); the response there is already < 1e-300."""


def band_edges(center_hz: float, bandwidth_hz: float) -> tuple[float, float]:
    """Arithmetic band edges ``(fc − B/2, fc + B/2)`` of a band specification."""
    half = 0.5 * bandwidth_hz
    return center_hz - half, center_hz + half


def butterworth_bandpass_power(
    frequency_hz: FloatArray, low_edge_hz: float, high_edge_hz: float, order: int
) -> FloatArray:
    """Power response of an n-th order Butterworth band-pass filter.

    Low-pass → band-pass transformation with geometric centre ``f0 = √(f_lo·f_hi)``
    and 3 dB bandwidth ``B = f_hi − f_lo``::

        Ω(f)   = (f² − f_lo·f_hi) / (B·f)          (Ω = ±1 at the band edges)
        |H|²   = 1 / (1 + Ω^(2n))

    The specified band edges are therefore exactly the −3 dB points.
    """
    if not 0.0 < low_edge_hz < high_edge_hz:
        raise ValueError("Band-pass edges must satisfy 0 < f_lo < f_hi")
    if order < 1:
        raise ValueError("Filter order must be ≥ 1")
    f = np.maximum(np.asarray(frequency_hz, dtype=np.float64), _MIN_FREQUENCY_HZ)
    bandwidth = high_edge_hz - low_edge_hz
    omega = np.minimum(np.abs((f * f - low_edge_hz * high_edge_hz) / (bandwidth * f)), _MAX_NORMALISED)
    return 1.0 / (1.0 + np.power(omega, 2 * order))


def butterworth_noise_bandwidth(bandwidth_hz: float, order: int) -> float:
    """Equivalent noise bandwidth of an n-th order Butterworth response.

    ``B_N = B_3dB · (π / 2n) / sin(π / 2n)`` — exact for the low-pass prototype and
    the standard narrow-band approximation for band-pass responses
    (n = 1 → 1.571·B, n = 4 → 1.026·B, n → ∞ → B).
    """
    x = math.pi / (2 * order)
    return bandwidth_hz * x / math.sin(x)


def operating_band_rolloff(
    frequency_hz: FloatArray, low_edge_hz: float, high_edge_hz: float, order: int = 2
) -> FloatArray:
    """Response of an active device's operating band: exactly flat inside the band,
    with a Butterworth-like roll-off outside it.

    The distance outside the band is normalised to a quarter of the bandwidth, so the
    response is −3 dB at ``B/4`` beyond either edge and falls at ``20·n`` dB/decade
    further out. Inside the band the specified gain applies unmodified, so KPIs match
    the datasheet values the user entered.
    """
    f = np.asarray(frequency_hz, dtype=np.float64)
    scale = max(0.25 * (high_edge_hz - low_edge_hz), 1.0)
    distance = np.maximum(low_edge_hz - f, 0.0) + np.maximum(f - high_edge_hz, 0.0)
    return 1.0 / (1.0 + np.power(np.minimum(distance / scale, _MAX_NORMALISED), 2 * order))


def skin_effect_loss_db(
    frequency_hz: FloatArray, loss_at_reference_db: float, reference_hz: float
) -> FloatArray:
    """Conductor (skin-effect) loss scaling of a transmission line: ``L(f) ∝ √f``."""
    f = np.maximum(np.asarray(frequency_hz, dtype=np.float64), 0.0)
    return loss_at_reference_db * np.sqrt(f / reference_hz)
