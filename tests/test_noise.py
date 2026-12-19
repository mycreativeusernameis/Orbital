from __future__ import annotations

import pytest

from orbital.core import units
from orbital.core.errors import UnitError
from orbital.engine import noise


def _friis_reference(factors: list[float], gains: list[float]) -> float:
    """Independent textbook evaluation of Friis' formula."""
    total = factors[0]
    product = 1.0
    for index in range(1, len(factors)):
        product *= gains[index - 1]
        total += (factors[index] - 1.0) / product
    return total


def test_friis_matches_textbook_formula() -> None:
    # LNA (G 20 dB, NF 1 dB) → mixer (G −7 dB, NF 8 dB) → IF amp (G 30 dB, NF 4 dB)
    factors = [units.db_to_linear(nf) for nf in (1.0, 8.0, 4.0)]
    gains = [units.db_to_linear(g) for g in (20.0, -7.0, 30.0)]
    points = noise.friis_cascade(factors, gains)
    assert points[-1].cumulative_noise_factor == pytest.approx(_friis_reference(factors, gains), rel=1e-12)
    assert points[-1].cumulative_gain_db == pytest.approx(43.0)
    assert points[0].cumulative_noise_figure_db == pytest.approx(1.0)


def test_contributions_sum_to_receiver_temperature() -> None:
    factors = [units.db_to_linear(nf) for nf in (0.6, 0.8, 7.5, 3.0)]
    gains = [units.db_to_linear(g) for g in (30.0, -0.8, -7.0, 25.0)]
    points = noise.friis_cascade(factors, gains)
    total = sum(p.contribution_k for p in points)
    assert total == pytest.approx(points[-1].cumulative_noise_temperature_k, rel=1e-12)
    # Temperature form: Te = Te1 + Te2/G1 + Te3/(G1G2) + …
    temps = [units.noise_factor_to_temperature(f) for f in factors]
    expected = temps[0] + temps[1] / gains[0] + temps[2] / (gains[0] * gains[1]) + temps[3] / (
        gains[0] * gains[1] * gains[2]
    )
    assert points[-1].cumulative_noise_temperature_k == pytest.approx(expected, rel=1e-12)


def test_loss_before_lna_hurts_more_than_after() -> None:
    lna = (units.db_to_linear(0.6), units.db_to_linear(30.0))
    cable = (units.db_to_linear(3.0), units.db_to_linear(-3.0))  # passive at T0: F = L
    loss_first = noise.cascade_noise_factor([cable[0], lna[0]], [cable[1], lna[1]])
    lna_first = noise.cascade_noise_factor([lna[0], cable[0]], [lna[1], cable[1]])
    assert units.noise_factor_to_figure(loss_first) == pytest.approx(3.6, abs=0.01)
    assert units.noise_factor_to_figure(lna_first) == pytest.approx(0.6, abs=0.01)


def test_single_passive_stage_noise_figure_equals_loss() -> None:
    loss_db = 6.0
    factor = units.temperature_to_noise_factor(
        units.passive_noise_temperature(units.db_to_linear(loss_db), units.REFERENCE_TEMPERATURE_K)
    )
    assert noise.cascade_noise_factor([factor], [units.db_to_linear(-loss_db)]) == pytest.approx(
        units.db_to_linear(loss_db)
    )


def test_empty_cascade_and_input_validation() -> None:
    assert noise.friis_cascade([], []) == []
    assert noise.cascade_noise_factor([], []) == 1.0
    with pytest.raises(ValueError):
        noise.friis_cascade([1.0], [])
    with pytest.raises(UnitError):
        noise.friis_cascade([0.5], [10.0])
    with pytest.raises(UnitError):
        noise.friis_cascade([2.0], [0.0])


def test_system_temperature_and_g_over_t() -> None:
    t_sys = noise.system_noise_temperature(45.0, 46.4)
    assert t_sys == pytest.approx(91.4)
    assert noise.g_over_t_db(36.0, t_sys) == pytest.approx(36.0 - units.linear_to_db(91.4))
    assert noise.snr_db(1e-9, 1e-11) == pytest.approx(20.0)
