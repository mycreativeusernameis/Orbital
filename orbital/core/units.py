"""Physical constants and *explicit* unit conversions.

Conventions
-----------
* Internally every quantity is SI: hertz, kelvin, watt and **linear** power ratios.
* Logarithmic quantities always carry their unit in the identifier:
  ``*_db`` (power ratio, dB), ``*_dbm`` (power re 1 mW), ``*_dbi`` (gain re isotropic).
* Every conversion between the linear and logarithmic domains goes through a
  function in this module. No other module writes ``10 * log10(...)`` inline,
  so dB and linear quantities can never be mixed silently.

All functions accept a Python ``float`` or a NumPy array. Scalars in → ``float`` out,
arrays in → arrays out.

Key relations (IEEE, T0 = 290 K)::

    x_lin  = 10^(x_dB / 10)                  x_dB = 10·log10(x_lin)
    P_W    = 10^(P_dBm / 10) · 1e-3          P_dBm = 10·log10(P_W / 1 mW)
    F      = 10^(NF / 10)                    NF = 10·log10(F)
    Te     = (F − 1)·T0                      F = 1 + Te / T0
    N      = k·T·B                           (available thermal noise power)
    Te_passive = (L − 1)·T_phys              (matched lossy two-port, L ≥ 1)
"""

from __future__ import annotations

import math
from typing import Final, TypeAlias, overload

import numpy as np
from numpy.typing import NDArray

from orbital.core.errors import UnitError

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------

BOLTZMANN_J_PER_K: Final[float] = 1.380649e-23
"""Boltzmann constant k (exact since the 2019 SI redefinition), J/K."""

REFERENCE_TEMPERATURE_K: Final[float] = 290.0
"""IEEE standard reference temperature T0 used to define the noise figure, K."""

MILLIWATT_W: Final[float] = 1e-3

# Documentation-only aliases: they make units visible in signatures.
Decibel: TypeAlias = float
DecibelMilliwatt: TypeAlias = float
Kelvin: TypeAlias = float
Hertz: TypeAlias = float
Watt: TypeAlias = float
LinearRatio: TypeAlias = float

FloatArray: TypeAlias = NDArray[np.float64]


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def _is_scalar(value: object) -> bool:
    """Fast check used to route Python scalars around NumPy's per-call overhead."""
    return isinstance(value, (float, int)) and not isinstance(value, bool)


def _as_array(value: float | FloatArray) -> FloatArray:
    return np.asarray(value, dtype=np.float64)


def _restore(result: FloatArray, original: float | FloatArray) -> float | FloatArray:
    """Return a plain float when the caller passed a scalar."""
    if np.ndim(original) == 0:
        return float(result)
    return result


def _require_positive(arr: FloatArray, what: str) -> None:
    if not np.all(np.isfinite(arr)):
        raise UnitError(f"{what} must be finite")
    if np.any(arr <= 0.0):
        raise UnitError(f"{what} must be strictly positive to be expressed in dB")


# ----------------------------------------------------------------------------
# dB ↔ linear power ratios
# ----------------------------------------------------------------------------


@overload
def db_to_linear(value_db: float) -> float: ...
@overload
def db_to_linear(value_db: FloatArray) -> FloatArray: ...
def db_to_linear(value_db: float | FloatArray) -> float | FloatArray:
    """Power ratio in dB → linear power ratio: ``x = 10^(dB/10)``."""
    if _is_scalar(value_db):
        return 10.0 ** (value_db / 10.0)
    return _restore(np.power(10.0, _as_array(value_db) / 10.0), value_db)


@overload
def linear_to_db(ratio: float) -> float: ...
@overload
def linear_to_db(ratio: FloatArray) -> FloatArray: ...
def linear_to_db(ratio: float | FloatArray) -> float | FloatArray:
    """Linear power ratio → dB: ``dB = 10·log10(x)``.

    Raises:
        UnitError: if any value is ≤ 0 or not finite.
    """
    if _is_scalar(ratio):
        if not (math.isfinite(ratio) and ratio > 0.0):
            raise UnitError("Power ratio must be finite and strictly positive to be expressed in dB")
        return 10.0 * math.log10(ratio)
    arr = _as_array(ratio)
    _require_positive(arr, "Power ratio")
    return _restore(10.0 * np.log10(arr), ratio)


def linear_to_db_floor(ratio: float | FloatArray, floor_db: Decibel = -400.0) -> float | FloatArray:
    """Like :func:`linear_to_db` but clamps non-positive values to ``floor_db``.

    Intended for *display* arrays (spectra) where deep nulls are legitimate and an
    exception would be unhelpful. Never use it for KPI computations.
    """
    arr = _as_array(ratio)
    floor_linear = 10.0 ** (floor_db / 10.0)
    safe = np.where(np.isfinite(arr) & (arr > floor_linear), arr, floor_linear)
    return _restore(10.0 * np.log10(safe), ratio)


# ----------------------------------------------------------------------------
# Absolute power
# ----------------------------------------------------------------------------


def dbm_to_watts(power_dbm: float | FloatArray) -> float | FloatArray:
    """Power in dBm → watts: ``P = 10^(dBm/10) · 1 mW``."""
    if _is_scalar(power_dbm):
        return 10.0 ** (power_dbm / 10.0) * MILLIWATT_W
    return _restore(np.power(10.0, _as_array(power_dbm) / 10.0) * MILLIWATT_W, power_dbm)


def watts_to_dbm(power_w: float | FloatArray) -> float | FloatArray:
    """Power in watts → dBm: ``dBm = 10·log10(P / 1 mW)``."""
    if _is_scalar(power_w):
        return linear_to_db(power_w / MILLIWATT_W)
    arr = _as_array(power_w)
    _require_positive(arr, "Power")
    return _restore(10.0 * np.log10(arr / MILLIWATT_W), power_w)


def dbw_to_dbm(power_dbw: float) -> float:
    """dBW → dBm (+30 dB)."""
    return float(power_dbw) + 30.0


def dbm_to_dbw(power_dbm: float) -> float:
    """dBm → dBW (−30 dB)."""
    return float(power_dbm) - 30.0


# ----------------------------------------------------------------------------
# Noise figure / noise factor / equivalent noise temperature
# ----------------------------------------------------------------------------


def noise_figure_to_factor(nf_db: float | FloatArray) -> float | FloatArray:
    """Noise figure (dB) → noise factor F (linear): ``F = 10^(NF/10)``."""
    return db_to_linear(nf_db)


def noise_factor_to_figure(noise_factor: float | FloatArray) -> float | FloatArray:
    """Noise factor F (linear, ≥ 1) → noise figure (dB)."""
    if _is_scalar(noise_factor):
        if not math.isfinite(noise_factor):
            raise UnitError("Noise factor must be finite")
        if noise_factor < 1.0 - 1e-12:
            raise UnitError("Noise factor must be ≥ 1 (a two-port cannot remove noise)")
        return 10.0 * math.log10(max(noise_factor, 1.0))
    arr = _as_array(noise_factor)
    if not np.all(np.isfinite(arr)):
        raise UnitError("Noise factor must be finite")
    if np.any(arr < 1.0 - 1e-12):
        raise UnitError("Noise factor must be ≥ 1 (a two-port cannot remove noise)")
    # Clamp round-off below 1 (e.g. 0.9999999999999) before taking the log.
    return _restore(10.0 * np.log10(np.maximum(arr, 1.0)), noise_factor)


def noise_factor_to_temperature(
    noise_factor: float | FloatArray, reference_k: Kelvin = REFERENCE_TEMPERATURE_K
) -> float | FloatArray:
    """Noise factor F → equivalent input noise temperature: ``Te = (F − 1)·T0``."""
    if _is_scalar(noise_factor):
        return (noise_factor - 1.0) * reference_k
    arr = _as_array(noise_factor)
    return _restore((arr - 1.0) * reference_k, noise_factor)


def temperature_to_noise_factor(
    temperature_k: float | FloatArray, reference_k: Kelvin = REFERENCE_TEMPERATURE_K
) -> float | FloatArray:
    """Equivalent noise temperature → noise factor: ``F = 1 + Te/T0``."""
    if _is_scalar(temperature_k):
        if temperature_k < 0.0:
            raise UnitError("Noise temperature must be ≥ 0 K")
        return 1.0 + temperature_k / reference_k
    arr = _as_array(temperature_k)
    if np.any(arr < 0.0):
        raise UnitError("Noise temperature must be ≥ 0 K")
    return _restore(1.0 + arr / reference_k, temperature_k)


def noise_figure_to_temperature(
    nf_db: float | FloatArray, reference_k: Kelvin = REFERENCE_TEMPERATURE_K
) -> float | FloatArray:
    """Noise figure (dB) → equivalent noise temperature (K)."""
    return noise_factor_to_temperature(noise_figure_to_factor(nf_db), reference_k)


def temperature_to_noise_figure(
    temperature_k: float | FloatArray, reference_k: Kelvin = REFERENCE_TEMPERATURE_K
) -> float | FloatArray:
    """Equivalent noise temperature (K) → noise figure (dB)."""
    return noise_factor_to_figure(temperature_to_noise_factor(temperature_k, reference_k))


def passive_noise_temperature(
    loss_linear: float | FloatArray, physical_temperature_k: Kelvin
) -> float | FloatArray:
    """Equivalent input noise temperature of a matched, lossy passive two-port.

    ``Te = (L − 1)·T_phys`` with ``L = 1/G ≥ 1``. At ``T_phys = T0`` this gives
    ``F = L`` (the noise figure equals the loss in dB).
    """
    arr = _as_array(loss_linear)
    if np.any(arr < 1.0 - 1e-12):
        raise UnitError("Passive loss must be ≥ 1 (0 dB)")
    if physical_temperature_k < 0:
        raise UnitError("Physical temperature must be ≥ 0 K")
    return _restore((np.maximum(arr, 1.0) - 1.0) * physical_temperature_k, loss_linear)


# ----------------------------------------------------------------------------
# Thermal noise
# ----------------------------------------------------------------------------


def noise_density_w_per_hz(temperature_k: float | FloatArray) -> float | FloatArray:
    """Available noise power spectral density ``N0 = k·T`` (W/Hz)."""
    return _restore(BOLTZMANN_J_PER_K * _as_array(temperature_k), temperature_k)


def thermal_noise_power_w(temperature_k: Kelvin, bandwidth_hz: Hertz) -> Watt:
    """Available thermal noise power ``N = k·T·B`` (W)."""
    if bandwidth_hz <= 0:
        raise UnitError("Noise bandwidth must be > 0 Hz")
    if temperature_k < 0:
        raise UnitError("Noise temperature must be ≥ 0 K")
    return BOLTZMANN_J_PER_K * float(temperature_k) * float(bandwidth_hz)
