"""Linear two-port stage models — the physics every component reduces to.

A receiver stage is fully described (for noise/gain analysis) by three functions of
the frequency at its *input*:

* ``gain(f)`` — available power gain, linear;
* ``output_noise_temperature(f)`` — noise *added* by the stage, referred to its
  output and expressed as a temperature: ``Te(f) · G(f)`` [K];
* ``output_frequency(f)`` / ``input_frequency(f)`` — frequency translation (mixers).

``Te·G`` is used instead of ``Te`` because it stays finite where a passive stage's
gain collapses (filter stop-band): ``(1/G − 1)·T_phys·G = (1 − G)·T_phys``.

The solver evaluates the models at the carrier frequency (spot-frequency cascade
analysis); the spectrum synthesiser evaluates the *same* models over a frequency
grid, so plots and KPIs can never disagree.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

import numpy as np

from orbital.core import units
from orbital.core.units import FloatArray
from orbital.engine import responses

MIN_GAIN_LINEAR = 1e-30
"""Gain floor (−300 dB) that keeps deep stop-bands finite and log-safe."""


class StageKind(StrEnum):
    ACTIVE = "active"
    PASSIVE = "passive"
    CONVERTER = "converter"


class ConversionMode(StrEnum):
    """Which mixing product a frequency converter selects."""

    DIFFERENCE = "difference"
    SUM = "sum"

    @property
    def label(self) -> str:
        return "Difference |f_RF − f_LO| (down-conversion)" if self is ConversionMode.DIFFERENCE else "Sum f_RF + f_LO (up-conversion)"


# ----------------------------------------------------------------------------
# Inputs to stage construction
# ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LoDrive:
    """Local-oscillator signal delivered to a converter's LO port."""

    frequency_hz: float
    power_dbm: float
    source_id: str


@dataclass(frozen=True, slots=True)
class OperatingPoint:
    """Everything the solver knows about the signal arriving at a stage input."""

    input_frequency_hz: float
    channel_bandwidth_hz: float
    lo: LoDrive | None = None


@dataclass(frozen=True, slots=True)
class SourceModel:
    """Signal and noise delivered by a receive antenna at its output terminals."""

    carrier_frequency_hz: float
    incident_power_dbm: float
    """Power captured by an isotropic (0 dBi) aperture: EIRP − path loss."""
    antenna_gain_dbi: float
    antenna_noise_temperature_k: float
    channel_bandwidth_hz: float
    """Noise-equivalent bandwidth of the received channel (≈ symbol rate)."""

    @property
    def carrier_power_dbm(self) -> float:
        """Carrier power at the antenna terminals: incident power + antenna gain."""
        return self.incident_power_dbm + self.antenna_gain_dbi

    @property
    def carrier_power_w(self) -> float:
        return float(units.dbm_to_watts(self.carrier_power_dbm))


# ----------------------------------------------------------------------------
# Stage model hierarchy
# ----------------------------------------------------------------------------


class StageModel(ABC):
    """Abstract linear two-port evaluated as a function of input frequency."""

    kind: ClassVar[StageKind]

    @abstractmethod
    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        """Linear available power gain before flooring."""

    @abstractmethod
    def output_noise_temperature(self, f_in: FloatArray) -> FloatArray:
        """Noise added by the stage at its output, as a temperature ``Te·G`` (K)."""

    def gain(self, f_in: FloatArray) -> FloatArray:
        """Linear available power gain at the given input frequencies."""
        return np.maximum(self._raw_gain(np.asarray(f_in, dtype=np.float64)), MIN_GAIN_LINEAR)

    def output_frequency(self, f_in: FloatArray) -> FloatArray:
        return np.asarray(f_in, dtype=np.float64)

    def input_frequency(self, f_out: FloatArray) -> FloatArray:
        """Inverse of :meth:`output_frequency` for the selected (wanted) sideband."""
        return np.asarray(f_out, dtype=np.float64)

    @property
    def noise_bandwidth_hz(self) -> float | None:
        """Equivalent noise bandwidth if the stage is band-limiting, else ``None``."""
        return None

    @property
    def passband_hz(self) -> tuple[float, float] | None:
        """Specified pass/operating band at the stage input, if any."""
        return None

    # -- scalar conveniences used by the cascade solver -----------------------

    def gain_at(self, f_in_hz: float) -> float:
        return float(self.gain(np.array([f_in_hz]))[0])

    def noise_temperature_at(self, f_in_hz: float) -> float:
        """Equivalent input noise temperature ``Te`` at one frequency (K)."""
        f = np.array([f_in_hz])
        return float(self.output_noise_temperature(f)[0] / self.gain(f)[0])

    def output_frequency_at(self, f_in_hz: float) -> float:
        return float(self.output_frequency(np.array([f_in_hz]))[0])


@dataclass(frozen=True)
class ActiveStage(StageModel):
    """Amplifier: specified gain and noise figure inside its operating band."""

    gain_db: float
    noise_figure_db: float
    band_low_hz: float | None = None
    band_high_hz: float | None = None
    rolloff_order: int = 2
    kind: ClassVar[StageKind] = StageKind.ACTIVE

    @property
    def noise_temperature_k(self) -> float:
        return float(units.noise_figure_to_temperature(self.noise_figure_db))

    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        flat = float(units.db_to_linear(self.gain_db))
        if self.band_low_hz is None or self.band_high_hz is None:
            return np.full_like(f_in, flat)
        shape = responses.operating_band_rolloff(f_in, self.band_low_hz, self.band_high_hz, self.rolloff_order)
        return flat * shape

    def output_noise_temperature(self, f_in: FloatArray) -> FloatArray:
        return self.noise_temperature_k * self.gain(f_in)

    @property
    def passband_hz(self) -> tuple[float, float] | None:
        if self.band_low_hz is None or self.band_high_hz is None:
            return None
        return (self.band_low_hz, self.band_high_hz)


@dataclass(frozen=True)
class PassiveStage(StageModel, ABC):
    """Matched, lossy passive two-port at a physical temperature.

    With ``G = 1/L``: ``Te = (L − 1)·T_phys``  ⇒  ``Te·G = (1 − G)·T_phys``.
    Subclasses only define the transmission ``G(f)``.
    """

    physical_temperature_k: float
    kind: ClassVar[StageKind] = StageKind.PASSIVE

    def output_noise_temperature(self, f_in: FloatArray) -> FloatArray:
        g = self.gain(f_in)
        return (1.0 - np.minimum(g, 1.0)) * self.physical_temperature_k


@dataclass(frozen=True)
class FlatLoss(PassiveStage):
    """Frequency-independent insertion loss (cable, attenuator)."""

    loss_db: float

    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        return np.full_like(f_in, float(units.db_to_linear(-self.loss_db)))


@dataclass(frozen=True)
class SkinEffectLine(PassiveStage):
    """Transmission line whose loss scales with √f (conductor loss)."""

    loss_at_reference_db: float
    reference_frequency_hz: float

    def loss_db(self, f_in: FloatArray) -> FloatArray:
        return responses.skin_effect_loss_db(f_in, self.loss_at_reference_db, self.reference_frequency_hz)

    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        return units.db_to_linear(-self.loss_db(f_in))  # type: ignore[return-value]


@dataclass(frozen=True)
class ButterworthBandpass(PassiveStage):
    """Band-pass filter: passband insertion loss × Butterworth selectivity."""

    low_edge_hz: float
    high_edge_hz: float
    order: int
    insertion_loss_db: float

    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        il = float(units.db_to_linear(-self.insertion_loss_db))
        return il * responses.butterworth_bandpass_power(f_in, self.low_edge_hz, self.high_edge_hz, self.order)

    @property
    def noise_bandwidth_hz(self) -> float | None:
        return responses.butterworth_noise_bandwidth(self.high_edge_hz - self.low_edge_hz, self.order)

    @property
    def passband_hz(self) -> tuple[float, float] | None:
        return (self.low_edge_hz, self.high_edge_hz)


@dataclass(frozen=True)
class ConverterStage(StageModel):
    """Mixer modelled as a single-sideband (SSB) frequency converter.

    * Gain: conversion gain (negative dB = conversion loss), flat.
    * Noise: SSB noise figure; image-band noise is **not** folded into the cascade
      (the solver reports the image frequency and the pre-selection rejection instead).
    * Frequency: ``f_IF = |f_RF − f_LO|`` (difference) or ``f_RF + f_LO`` (sum).
      For difference mixing the wanted sideband is fixed by the operating point:
      low-side injection (``f_LO < f_RF``) or high-side injection (spectrally inverted).
    """

    conversion_gain_db: float
    noise_figure_db: float
    lo_frequency_hz: float
    mode: ConversionMode = ConversionMode.DIFFERENCE
    high_side_injection: bool = False
    kind: ClassVar[StageKind] = StageKind.CONVERTER

    @property
    def noise_temperature_k(self) -> float:
        return float(units.noise_figure_to_temperature(self.noise_figure_db))

    def _raw_gain(self, f_in: FloatArray) -> FloatArray:
        return np.full_like(f_in, float(units.db_to_linear(self.conversion_gain_db)))

    def output_noise_temperature(self, f_in: FloatArray) -> FloatArray:
        return self.noise_temperature_k * self.gain(f_in)

    def output_frequency(self, f_in: FloatArray) -> FloatArray:
        f = np.asarray(f_in, dtype=np.float64)
        if self.mode is ConversionMode.SUM:
            return f + self.lo_frequency_hz
        return np.abs(f - self.lo_frequency_hz)

    def input_frequency(self, f_out: FloatArray) -> FloatArray:
        f = np.asarray(f_out, dtype=np.float64)
        if self.mode is ConversionMode.SUM:
            return f - self.lo_frequency_hz
        if self.high_side_injection:
            return self.lo_frequency_hz - f
        return f + self.lo_frequency_hz

    def image_frequency(self, f_rf_hz: float) -> float:
        """Input frequency that produces the same output frequency as ``f_rf_hz``."""
        if self.mode is ConversionMode.SUM:
            return 2.0 * self.lo_frequency_hz + f_rf_hz
        return 2.0 * self.lo_frequency_hz - f_rf_hz
