from __future__ import annotations

import numpy as np
import pytest

from orbital.core import units
from orbital.engine import responses
from orbital.engine.stage import (
    ActiveStage,
    ButterworthBandpass,
    ConversionMode,
    ConverterStage,
    FlatLoss,
    SkinEffectLine,
)


def test_flat_loss_gain_and_noise() -> None:
    stage = FlatLoss(physical_temperature_k=290.0, loss_db=3.0)
    assert units.linear_to_db(stage.gain_at(1e9)) == pytest.approx(-3.0)
    loss = units.db_to_linear(3.0)
    assert stage.noise_temperature_at(1e9) == pytest.approx((loss - 1.0) * 290.0)


def test_butterworth_edges_are_minus_3_db_and_center_has_insertion_loss() -> None:
    stage = ButterworthBandpass(
        physical_temperature_k=290.0, low_edge_hz=52e6, high_edge_hz=88e6, order=6, insertion_loss_db=2.0
    )
    assert units.linear_to_db(stage.gain_at(70e6)) == pytest.approx(-2.0, abs=1e-3)
    assert units.linear_to_db(stage.gain_at(52e6)) == pytest.approx(-5.0103, abs=1e-3)
    assert units.linear_to_db(stage.gain_at(88e6)) == pytest.approx(-5.0103, abs=1e-3)
    assert stage.passband_hz == (52e6, 88e6)


def test_passive_stopband_noise_tends_to_physical_temperature() -> None:
    stage = ButterworthBandpass(
        physical_temperature_k=290.0, low_edge_hz=1.9e9, high_edge_hz=2.0e9, order=5, insertion_loss_db=1.0
    )
    far = np.array([10e9])
    assert stage.gain(far)[0] < 1e-15  # ≈ −199 dB for Ω ≈ 96, n = 5
    assert stage.output_noise_temperature(far)[0] == pytest.approx(290.0, rel=1e-6)


def test_butterworth_noise_bandwidth() -> None:
    assert responses.butterworth_noise_bandwidth(1.0, 1) == pytest.approx(np.pi / 2)
    assert responses.butterworth_noise_bandwidth(1.0, 4) == pytest.approx(1.0262, abs=1e-4)


def test_active_stage_is_flat_in_band_and_rolls_off_outside() -> None:
    stage = ActiveStage(gain_db=30.0, noise_figure_db=0.6, band_low_hz=10.7e9, band_high_hz=12.7e9)
    for f in (10.7e9, 11.7e9, 12.7e9):
        assert units.linear_to_db(stage.gain_at(f)) == pytest.approx(30.0)
    # −3 dB a quarter bandwidth beyond the edge
    assert units.linear_to_db(stage.gain_at(12.7e9 + 0.5e9)) == pytest.approx(30.0 - 3.0103, abs=1e-3)
    assert stage.gain_at(7.8e9) < stage.gain_at(11.7e9) / 1000
    assert stage.noise_temperature_at(11.7e9) == pytest.approx(42.96, abs=0.01)


def test_skin_effect_line_scales_with_sqrt_frequency() -> None:
    line = SkinEffectLine(physical_temperature_k=290.0, loss_at_reference_db=4.0, reference_frequency_hz=10e9)
    assert units.linear_to_db(line.gain_at(10e9)) == pytest.approx(-4.0)
    assert units.linear_to_db(line.gain_at(2.5e9)) == pytest.approx(-2.0)


@pytest.mark.parametrize(
    ("f_rf", "f_lo", "high_side", "f_if", "image"),
    [
        (11.725e9, 9.75e9, False, 1.975e9, 7.775e9),
        (1.975e9, 2.045e9, True, 70e6, 2.115e9),
    ],
)
def test_converter_frequency_plan(f_rf: float, f_lo: float, high_side: bool, f_if: float, image: float) -> None:
    mixer = ConverterStage(
        conversion_gain_db=-7.0, noise_figure_db=7.5, lo_frequency_hz=f_lo, high_side_injection=high_side
    )
    assert mixer.output_frequency_at(f_rf) == pytest.approx(f_if)
    assert mixer.input_frequency(np.array([f_if]))[0] == pytest.approx(f_rf)
    assert mixer.image_frequency(f_rf) == pytest.approx(image)
    # Inverse mapping is consistent over a band, including spectral inversion.
    grid = np.linspace(f_if - 10e6, f_if + 10e6, 5)
    np.testing.assert_allclose(mixer.output_frequency(mixer.input_frequency(grid)), grid)
    if high_side:
        assert np.all(np.diff(mixer.input_frequency(grid)) < 0)


def test_sum_mode_upconversion() -> None:
    mixer = ConverterStage(
        conversion_gain_db=-6.0, noise_figure_db=6.0, lo_frequency_hz=1e9, mode=ConversionMode.SUM
    )
    assert mixer.output_frequency_at(70e6) == pytest.approx(1.07e9)
    assert mixer.input_frequency(np.array([1.07e9]))[0] == pytest.approx(70e6)
