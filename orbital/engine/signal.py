"""Carrier (signal) power propagation and spectral shape."""

from __future__ import annotations

from typing import Final

import numpy as np

from orbital.core.units import FloatArray

DEFAULT_ROLLOFF: Final[float] = 0.20
"""Raised-cosine roll-off factor of the displayed carrier (DVB-S2 typical)."""


def raised_cosine_psd(
    frequency_hz: FloatArray, center_hz: float, symbol_rate_hz: float, rolloff: float = DEFAULT_ROLLOFF
) -> FloatArray:
    """Normalised power spectral density of a raised-cosine-shaped carrier.

    The returned density (1/Hz) integrates to 1 over frequency, so multiplying by the
    carrier power in watts gives W/Hz. The occupied bandwidth is ``(1 + α)·Rs``; the
    noise-equivalent (Nyquist) bandwidth is ``Rs``::

        |Δf| ≤ (1−α)Rs/2         : 1/Rs
        (1−α)Rs/2 < |Δf| ≤ (1+α)Rs/2 : (1/2Rs)·[1 + cos(π/(α·Rs)·(|Δf| − (1−α)Rs/2))]
        otherwise               : 0
    """
    if symbol_rate_hz <= 0:
        raise ValueError("Symbol rate must be > 0")
    if not 0.0 < rolloff <= 1.0:
        raise ValueError("Roll-off must be in (0, 1]")
    offset = np.abs(np.asarray(frequency_hz, dtype=np.float64) - center_hz)
    flat_edge = 0.5 * (1.0 - rolloff) * symbol_rate_hz
    outer_edge = 0.5 * (1.0 + rolloff) * symbol_rate_hz
    density = np.zeros_like(offset)
    density[offset <= flat_edge] = 1.0 / symbol_rate_hz
    transition = (offset > flat_edge) & (offset <= outer_edge)
    phase = np.pi / (rolloff * symbol_rate_hz) * (offset[transition] - flat_edge)
    density[transition] = (1.0 + np.cos(phase)) / (2.0 * symbol_rate_hz)
    return density


def occupied_bandwidth(symbol_rate_hz: float, rolloff: float = DEFAULT_ROLLOFF) -> float:
    """Occupied bandwidth ``(1 + α)·Rs`` of a raised-cosine carrier."""
    return (1.0 + rolloff) * symbol_rate_hz
