from __future__ import annotations

import math

import numpy as np
import pytest

from orbital.core import units
from orbital.core.errors import UnitError
from orbital.core.formatting import format_db, format_frequency, format_temperature


def test_db_linear_round_trip_scalar_and_array() -> None:
    assert units.db_to_linear(10.0) == pytest.approx(10.0)
    assert units.db_to_linear(-3.0) == pytest.approx(0.501187, rel=1e-6)
    assert units.linear_to_db(2.0) == pytest.approx(3.010300, rel=1e-6)
    values = np.array([-20.0, 0.0, 3.0, 47.5])
    np.testing.assert_allclose(units.linear_to_db(units.db_to_linear(values)), values)
    assert isinstance(units.db_to_linear(1.0), float)
    assert isinstance(units.db_to_linear(np.array([1.0])), np.ndarray)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.inf, math.nan])
def test_linear_to_db_rejects_non_positive_or_non_finite(bad: float) -> None:
    with pytest.raises(UnitError):
        units.linear_to_db(bad)
    with pytest.raises(UnitError):
        units.linear_to_db(np.array([1.0, bad]))


def test_absolute_power_conversions() -> None:
    assert units.dbm_to_watts(30.0) == pytest.approx(1.0)
    assert units.watts_to_dbm(1e-3) == pytest.approx(0.0)
    assert units.dbw_to_dbm(-120.0) == -90.0
    assert units.dbm_to_dbw(-90.0) == -120.0


def test_noise_figure_factor_temperature_relations() -> None:
    nf = units.linear_to_db(2.0)
    assert units.noise_figure_to_factor(nf) == pytest.approx(2.0)
    assert units.noise_figure_to_temperature(nf) == pytest.approx(290.0)
    assert units.temperature_to_noise_figure(290.0) == pytest.approx(nf)
    assert units.noise_factor_to_temperature(1.0) == 0.0
    assert units.temperature_to_noise_factor(0.0) == 1.0
    # 0.6 dB LNA ≈ 43 K, a classic datasheet pair
    assert units.noise_figure_to_temperature(0.6) == pytest.approx(42.96, abs=0.01)


def test_noise_factor_below_one_is_rejected() -> None:
    with pytest.raises(UnitError):
        units.noise_factor_to_figure(0.9)
    with pytest.raises(UnitError):
        units.temperature_to_noise_factor(-1.0)


def test_passive_noise_temperature_equals_loss_at_reference() -> None:
    loss = units.db_to_linear(3.0)
    te = units.passive_noise_temperature(loss, units.REFERENCE_TEMPERATURE_K)
    # At T_phys = T0 the noise factor equals the loss: F = 1 + (L-1) = L.
    assert units.temperature_to_noise_factor(te) == pytest.approx(loss)
    # A cold passive adds proportionally less noise.
    assert units.passive_noise_temperature(loss, 20.0) == pytest.approx((loss - 1.0) * 20.0)
    with pytest.raises(UnitError):
        units.passive_noise_temperature(0.5, 290.0)


def test_thermal_noise_density_at_room_temperature() -> None:
    density_dbm_hz = units.watts_to_dbm(units.noise_density_w_per_hz(290.0))
    assert density_dbm_hz == pytest.approx(-173.975, abs=0.01)
    power = units.thermal_noise_power_w(290.0, 1e6)
    assert units.watts_to_dbm(power) == pytest.approx(-113.975, abs=0.01)
    with pytest.raises(UnitError):
        units.thermal_noise_power_w(290.0, 0.0)


def test_display_floor_never_raises() -> None:
    out = units.linear_to_db_floor(np.array([0.0, -1.0, 1.0]), floor_db=-200.0)
    np.testing.assert_allclose(out, [-200.0, -200.0, 0.0])


def test_formatting() -> None:
    assert format_frequency(11.7e9) == "11.700 GHz"
    assert format_frequency(70e6) == "70.000 MHz"
    assert format_db(-3.0) == "−3.00 dB"
    assert format_db(0.0001, 2) == "0.00 dB"
    assert format_temperature(math.nan) == "— K"
