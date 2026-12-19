from __future__ import annotations

import numpy as np
import pytest

from orbital.core import units
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.engine.spectrum import (
    GAUSSIAN_ENBW_FACTOR,
    SpectrumSettings,
    auto_rbw,
    gaussian_smooth,
    synthesize_spectrum,
)
from orbital.presets import load_preset


def test_auto_rbw_uses_1_3_sequence() -> None:
    assert auto_rbw(120e6) == pytest.approx(300e3)
    assert auto_rbw(400e3) == pytest.approx(1e3)
    assert auto_rbw(4e6) == pytest.approx(10e3)


def test_noise_floor_matches_cascade(registry) -> None:
    graph = load_preset("dual_conversion", registry)
    result = Simulator(registry).run(SimulationRequest(1, graph))
    chain = result.primary
    last = chain.point_count - 1
    trace = synthesize_spectrum(chain, last, rbw_hz=100e3)
    # Expected noise per RBW at the carrier: N0_out · ENBW
    stage = chain.stages[-1]
    expected = stage.noise_density_dbm_hz + units.linear_to_db(GAUSSIAN_ENBW_FACTOR * 100e3)
    assert trace.noise_floor_dbm == pytest.approx(expected, abs=0.05)
    # The carrier stands above the floor by about its in-RBW SNR.
    in_rbw_snr = chain.signal_dbm_at(last) - units.linear_to_db(chain.source.channel_bandwidth_hz) - (
        stage.noise_density_dbm_hz
    )
    peak_excess = trace.peak_dbm - trace.noise_floor_dbm
    assert peak_excess == pytest.approx(10 * np.log10(1 + 10 ** (in_rbw_snr / 10)), abs=0.3)
    assert trace.center_hz == pytest.approx(70e6)


def test_filter_shapes_the_noise_floor(registry) -> None:
    graph = load_preset("dual_conversion", registry)
    result = Simulator(registry).run(
        SimulationRequest(1, graph, SpectrumSettings(span_hz=120e6, rbw_hz=300e3))
    )
    trace = result.spectrum
    inside = trace.noise_dbm[np.abs(trace.frequency_hz - 70e6) < 5e6].mean()
    outside = trace.noise_dbm[np.abs(trace.frequency_hz - 70e6) > 50e6].mean()
    assert inside - outside > 20.0  # 36 MHz IF filter (order 6) after a 30 dB IF amplifier


def test_spectrum_follows_requested_probe(registry) -> None:
    graph = load_preset("dual_conversion", registry)
    simulator = Simulator(registry)
    default = simulator.run(SimulationRequest(1, graph.copy()))
    assert default.spectrum.probe_node_id == "sa1"
    at_lna = simulator.run(SimulationRequest(2, graph.copy(), SpectrumSettings(probe_node_id="lna1")))
    assert at_lna.spectrum.center_hz == pytest.approx(11.725e9)
    assert at_lna.spectrum.point_label == "LNA-1 output"


@pytest.mark.parametrize("sigma", [0.5, 3.0, 40.0, 300.0])  # 300 exercises the FFT path
def test_gaussian_smooth_impulse_response_is_the_normalised_gaussian(sigma: float) -> None:
    n = 4001
    impulse = np.zeros(n)
    impulse[n // 2] = 1.0
    response = gaussian_smooth(impulse, sigma)
    offsets = np.arange(n) - n // 2
    expected = np.exp(-0.5 * (offsets / sigma) ** 2)
    expected[np.abs(offsets) > int(4.0 * sigma + 0.5)] = 0.0  # kernel truncated at 4 σ
    expected /= expected.sum()
    np.testing.assert_allclose(response, expected, rtol=0, atol=1e-12)
    assert response.sum() == pytest.approx(1.0)


def test_gaussian_smooth_pads_with_edge_values_and_stays_in_range() -> None:
    ramp = np.linspace(1.0, 2.0, 101)
    smoothed = gaussian_smooth(ramp, 2000.0)  # kernel far wider than the data (RBW > span)
    assert smoothed.shape == ramp.shape
    assert np.all(smoothed >= 1.0) and np.all(smoothed <= 2.0)
    np.testing.assert_allclose(gaussian_smooth(np.full(64, 3.5), 7.0), 3.5)
    # Interior of a linear ramp is unchanged by a symmetric kernel.
    np.testing.assert_allclose(gaussian_smooth(ramp, 2.0)[20:-20], ramp[20:-20], rtol=1e-12)
