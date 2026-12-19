"""Spectrum synthesis at any point of a chain.

The displayed spectrum is computed from the *same* stage models as the KPIs:

1. Build a display grid around the carrier frequency at the measurement point.
2. Map every display frequency back through all preceding stages (inverting mixer
   translations, including spectral inversion for high-side injection) to find the
   frequency at each stage input and at the antenna.
3. Propagate forward:  ``T(f) ← T(f)·G_k(f) + Te_k(f)·G_k(f)``  for noise (starting
   from the antenna temperature) and ``S(f) ← S(f)·G_k(f)`` for the carrier
   (raised-cosine spectrum defined at the antenna).
4. Emulate the analyser's resolution-bandwidth filter: Gaussian smoothing of the PSD
   and scaling by the Gaussian filter's equivalent noise bandwidth.

The result is the *expected* display (noise-free). The GUI animates measurement
fluctuations around it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np

from orbital.core import units
from orbital.core.units import BOLTZMANN_J_PER_K, MILLIWATT_W
from orbital.engine.results import ChainResult, SpectrumTrace
from orbital.engine.signal import raised_cosine_psd

GAUSSIAN_ENBW_FACTOR: Final[float] = 1.0645
"""Equivalent noise bandwidth of a Gaussian RBW filter relative to its 3 dB bandwidth."""

_FWHM_TO_SIGMA: Final[float] = 1.0 / (2.0 * math.sqrt(2.0 * math.log(2.0)))
_KERNEL_TRUNCATE_SIGMAS: Final[float] = 4.0
_DIRECT_KERNEL_LIMIT: Final[int] = 512
"""Kernels up to this length use direct convolution; longer ones use the FFT."""
_DISPLAY_FLOOR_DB: Final[float] = -250.0


@dataclass(frozen=True, slots=True)
class SpectrumSettings:
    probe_node_id: str | None = None
    """Spectrum-analyser node or chain node to measure; ``None`` → automatic."""
    span_hz: float | None = None
    """Display span; ``None`` → 4 × channel bandwidth."""
    rbw_hz: float | None = None
    """Resolution bandwidth; ``None`` → span / 400 rounded to a 1-3 sequence."""
    points: int = 801


def auto_span(chain: ChainResult) -> float:
    return 4.0 * chain.source.channel_bandwidth_hz


def auto_rbw(span_hz: float) -> float:
    """Largest value of the 1-3-10 sequence not exceeding ``span / 400``."""
    target = span_hz / 400.0
    exponent = math.floor(math.log10(target))
    best = 10.0**exponent
    for mantissa in (1.0, 3.0):
        candidate = mantissa * 10.0**exponent
        if candidate <= target:
            best = candidate
    return best


def point_label(chain: ChainResult, point: int) -> str:
    return f"{chain.label_at(point)} terminals" if point == 0 else f"{chain.label_at(point)} output"


def synthesize_spectrum(
    chain: ChainResult,
    point: int,
    *,
    chain_index: int = 0,
    span_hz: float | None = None,
    rbw_hz: float | None = None,
    points: int = 801,
    probe_node_id: str | None = None,
    label: str | None = None,
) -> SpectrumTrace:
    if not 0 <= point < chain.point_count:
        raise ValueError(f"Measurement point {point} is outside the chain")
    points = max(int(points), 64)
    center = chain.frequency_at(point)
    span = min(span_hz or auto_span(chain), 1.98 * center)  # stay above DC
    rbw = rbw_hz or auto_rbw(span)
    frequency = np.linspace(center - span / 2.0, center + span / 2.0, points)

    stages = chain.stages[:point]
    stage_inputs: list[np.ndarray] = [frequency] * len(stages)
    f_out = frequency
    for index in range(len(stages) - 1, -1, -1):
        f_in = stages[index].model.input_frequency(f_out)
        stage_inputs[index] = f_in
        f_out = f_in
    f_antenna = f_out

    source = chain.source
    temperature = np.full_like(frequency, source.antenna_temperature_k)
    signal_psd = source.model.carrier_power_w * raised_cosine_psd(
        f_antenna, source.frequency_hz, source.channel_bandwidth_hz
    )
    for stage, f_in in zip(stages, stage_inputs, strict=True):
        gain = stage.model.gain(f_in)
        temperature = temperature * gain + stage.model.output_noise_temperature(f_in)
        signal_psd = signal_psd * gain

    noise_psd = BOLTZMANN_J_PER_K * temperature
    total_psd = noise_psd + signal_psd
    bin_width = frequency[1] - frequency[0]
    sigma_bins = rbw * _FWHM_TO_SIGMA / bin_width
    if sigma_bins > 0.3:
        noise_psd = gaussian_smooth(noise_psd, sigma_bins)
        total_psd = gaussian_smooth(total_psd, sigma_bins)
    enbw = GAUSSIAN_ENBW_FACTOR * rbw
    total_dbm = np.asarray(units.linear_to_db_floor(total_psd * enbw / MILLIWATT_W, _DISPLAY_FLOOR_DB))
    noise_dbm = np.asarray(units.linear_to_db_floor(noise_psd * enbw / MILLIWATT_W, _DISPLAY_FLOOR_DB))

    peak = int(np.argmax(total_dbm))
    return SpectrumTrace(
        frequency_hz=frequency,
        total_dbm=total_dbm,
        noise_dbm=noise_dbm,
        center_hz=center,
        span_hz=span,
        rbw_hz=rbw,
        chain_index=chain_index,
        point_index=point,
        point_label=label or point_label(chain, point),
        probe_node_id=probe_node_id,
        carrier_frequency_hz=center,
        channel_bandwidth_hz=source.channel_bandwidth_hz,
        signal_power_dbm=chain.signal_dbm_at(point),
        noise_floor_dbm=float(noise_dbm[points // 2]),
        peak_frequency_hz=float(frequency[peak]),
        peak_dbm=float(total_dbm[peak]),
    )


def gaussian_smooth(values: np.ndarray, sigma_bins: float) -> np.ndarray:
    """Gaussian smoothing (σ in bins) with edge-value padding: the analyser's RBW filter.

    Matches ``scipy.ndimage.gaussian_filter1d(values, sigma, mode="nearest")`` (kernel
    truncated at 4 σ) to machine precision; implemented in NumPy because SciPy would add
    ~1.5 s of start-up import time for this one operation.
    """
    values = np.asarray(values, dtype=float)
    radius = int(_KERNEL_TRUNCATE_SIGMAS * sigma_bins + 0.5)
    offsets = np.arange(-radius, radius + 1, dtype=float)
    kernel = np.exp(-0.5 * (offsets / sigma_bins) ** 2)
    kernel /= kernel.sum()
    padded = np.pad(values, radius, mode="edge")
    if kernel.size <= _DIRECT_KERNEL_LIMIT:
        return np.convolve(padded, kernel, mode="valid")  # symmetric kernel: convolution = correlation
    # Wide RBW relative to the bin width (e.g. RBW > span): FFT convolution, O(n log n).
    size = padded.size + kernel.size - 1
    n_fft = 1 << (size - 1).bit_length()
    full = np.fft.irfft(np.fft.rfft(padded, n_fft) * np.fft.rfft(kernel, n_fft), n_fft)
    smoothed = full[kernel.size - 1 : padded.size]
    # A weighted average never leaves the input's range; this clips FFT round-off.
    return np.clip(smoothed, values.min(), values.max())
