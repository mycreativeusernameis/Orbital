from __future__ import annotations

import pytest

from orbital.core import units
from orbital.core.issues import Severity
from orbital.engine.simulation import SimulationRequest, Simulator


def _run(registry, graph):
    return Simulator(registry).run(SimulationRequest(revision=1, graph=graph.copy()))


def _codes(result) -> set[str]:
    return {issue.code for issue in result.issues}


@pytest.fixture
def receiver(builder):
    """ANT → LNA → CBL → MIX(+LO) → IFA with hand-checkable numbers."""
    b = builder()
    b.add("ant", "antenna.rx", gain_dbi=36.0, noise_temperature_k=50.0, signal_power_dbm=-120.0,
          frequency_hz=12e9, bandwidth_hz=10e6)
    b.add("lna", "amp.lna", gain_db=25.0, noise_figure_db=1.0, frequency_hz=12e9, bandwidth_hz=2e9)
    b.add("cbl", "passive.cable", loss_db=3.0, physical_temperature_k=290.0)
    b.add("mix", "conv.mixer", conversion_gain_db=-6.0, noise_figure_db=8.0, required_lo_power_dbm=7.0)
    b.add("lo", "osc.lo", frequency_hz=10.8e9, output_power_dbm=10.0)
    b.add("ifa", "amp.if", gain_db=30.0, noise_figure_db=3.0, frequency_hz=1.2e9, bandwidth_hz=800e6)
    b.chain("ant", "lna", "cbl", "mix", "ifa")
    b.lo("lo", "mix")
    return b


def test_cascade_matches_hand_calculation(registry, receiver) -> None:
    result = _run(registry, receiver.graph)
    chain = result.primary
    assert chain is not None and chain.complete

    f = [units.db_to_linear(x) for x in (1.0, 3.0, 8.0, 3.0)]  # passive at T0: F = L
    g = [units.db_to_linear(x) for x in (25.0, -3.0, -6.0, 30.0)]
    expected_f = f[0] + (f[1] - 1) / g[0] + (f[2] - 1) / (g[0] * g[1]) + (f[3] - 1) / (g[0] * g[1] * g[2])
    k = chain.kpis
    assert k.composite_noise_factor == pytest.approx(expected_f, rel=1e-9)
    assert k.total_gain_db == pytest.approx(46.0)
    te = (expected_f - 1) * 290.0
    assert k.receiver_noise_temperature_k == pytest.approx(te, rel=1e-9)
    assert k.system_noise_temperature_k == pytest.approx(50.0 + te, rel=1e-9)
    assert k.g_over_t_db_k == pytest.approx(36.0 - units.linear_to_db(50.0 + te))

    signal_w = units.dbm_to_watts(-120.0 + 36.0)
    noise_w = units.BOLTZMANN_J_PER_K * (50.0 + te) * 10e6
    assert k.output_snr_db == pytest.approx(units.linear_to_db(signal_w / noise_w))
    assert k.input_snr_db == pytest.approx(units.linear_to_db(signal_w / (units.BOLTZMANN_J_PER_K * 50.0 * 10e6)))
    assert k.output_signal_power_dbm == pytest.approx(-84.0 + 46.0)
    assert k.output_noise_power_dbm == pytest.approx(units.watts_to_dbm(noise_w) + 46.0)
    assert k.carrier_to_noise_density_db_hz == pytest.approx(
        units.linear_to_db(signal_w / (units.BOLTZMANN_J_PER_K * (50.0 + te)))
    )

    # stage-by-stage: frequencies, signal levels and monotone noise accumulation
    assert [s.output_frequency_hz for s in chain.stages] == pytest.approx([12e9, 12e9, 1.2e9, 1.2e9])
    assert [s.signal_power_dbm for s in chain.stages] == pytest.approx([-59.0, -62.0, -68.0, -38.0])
    cumulative = [s.cumulative_noise_temperature_k for s in chain.stages]
    assert cumulative == sorted(cumulative)
    total_fraction = sum(s.contribution_fraction for s in chain.stages) + 50.0 / k.system_noise_temperature_k
    assert total_fraction == pytest.approx(1.0)
    assert chain.conversions[0].injection == "low-side"
    assert chain.conversions[0].image_hz == pytest.approx(9.6e9)


def test_missing_lo_interrupts_chain(registry, builder) -> None:
    b = builder()
    b.add("ant", "antenna.rx")
    b.add("lna", "amp.lna")
    b.add("mix", "conv.mixer")
    b.add("ifa", "amp.if")
    b.chain("ant", "lna", "mix", "ifa")
    result = _run(registry, b.graph)
    chain = result.primary
    assert not chain.complete
    assert chain.interrupted_at == "mix"
    assert [s.node_id for s in chain.stages] == ["lna"]
    assert "MIXER_NO_LO" in _codes(result)
    assert result.node_severity("mix") is Severity.ERROR


def test_probes_read_chain_points(registry, receiver) -> None:
    receiver.add("pm", "inst.power")
    receiver.wire("lna", "pm")
    result = _run(registry, receiver.graph)
    reading = result.probe("pm")
    lna = result.primary.stage_for("lna")
    assert reading.signal_power_dbm == pytest.approx(lna.signal_power_dbm)
    assert reading.snr_db == pytest.approx(lna.snr_db)
    assert reading.point_index == 1
    # probes never alter the cascade
    assert result.primary.kpis.composite_noise_figure_db == pytest.approx(
        _run(registry, receiver.graph.copy()).primary.kpis.composite_noise_figure_db
    )


def test_filter_out_of_band_and_noise_bandwidth(registry, builder) -> None:
    b = builder()
    b.add("ant", "antenna.rx", frequency_hz=12e9, bandwidth_hz=30e6)
    b.add("lna", "amp.lna", frequency_hz=12e9)
    b.add("bpf", "passive.bpf", center_frequency_hz=12e9, bandwidth_hz=20e6, order=5)
    b.chain("ant", "lna", "bpf")
    result = _run(registry, b.graph)
    chain = result.primary
    assert chain.bandwidth_limiter_id == "bpf"
    assert chain.noise_bandwidth_hz == pytest.approx(20e6 * (3.14159265 / 10) / 0.30901699, rel=1e-6)
    assert "FILTER_TOO_NARROW" in _codes(result)

    retuned = b.graph.copy()
    bpf = retuned.node("bpf")
    retuned.set_params("bpf", bpf.params.with_values(center_frequency_hz=13e9, bandwidth_hz=200e6))
    result = _run(registry, retuned)
    assert "FILTER_OUT_OF_BAND" in _codes(result)
    assert result.primary.stage_for("bpf").gain_db < -60.0


def test_amplifier_out_of_band_warning(registry, builder) -> None:
    b = builder()
    b.add("ant", "antenna.rx", frequency_hz=8.4e9)
    b.add("lna", "amp.lna", frequency_hz=12e9, bandwidth_hz=1e9)
    b.chain("ant", "lna")
    result = _run(registry, b.graph)
    assert "AMP_OUT_OF_BAND" in _codes(result)
    assert result.primary.stage_for("lna").gain_db < 0.0


def test_image_rejection_requires_preselection(registry, builder) -> None:
    b = builder()
    b.add("ant", "antenna.rx", frequency_hz=1.975e9, bandwidth_hz=10e6)
    b.add("amp", "amp.rf", frequency_hz=2e9, bandwidth_hz=2e9)
    b.add("mix", "conv.mixer")
    b.add("lo", "osc.lo", frequency_hz=2.045e9)
    b.chain("ant", "amp", "mix")
    b.lo("lo", "mix")
    result = _run(registry, b.graph)
    conversion = result.primary.conversions[0]
    assert conversion.injection == "high-side"
    assert conversion.if_hz == pytest.approx(70e6)
    assert conversion.image_rejection_db == pytest.approx(0.0, abs=1e-6)
    assert "IMAGE_UNFILTERED" in _codes(result)

    with_filter = builder()
    with_filter.graph = b.graph.copy()
    with_filter.graph.remove_connection(with_filter.graph.downstream_connection("amp", "out").id)
    with_filter.add("bpf", "passive.bpf", center_frequency_hz=1.975e9, bandwidth_hz=60e6, order=6)
    with_filter.chain("amp", "bpf", "mix")
    result = _run(registry, with_filter.graph)
    assert result.primary.conversions[0].image_rejection_db > 40.0
    assert "IMAGE_UNFILTERED" not in _codes(result)


def test_lo_drive_and_compression_warnings(registry, receiver) -> None:
    graph = receiver.graph.copy()
    graph.set_params("lo", graph.node("lo").params.with_values(output_power_dbm=0.0))
    graph.set_params("ant", graph.node("ant").params.with_values(signal_power_dbm=-20.0))
    codes = _codes(_run(registry, graph))
    assert "MIXER_LO_UNDERDRIVE" in codes
    assert "COMPRESSION" in codes


def test_zero_if_is_reported(registry, receiver) -> None:
    graph = receiver.graph.copy()
    graph.set_params("lo", graph.node("lo").params.with_values(frequency_hz=12e9))
    result = _run(registry, graph)
    assert "STAGE_INVALID" in _codes(result)
    assert result.primary.interrupted_at == "mix"


def test_architecture_description(registry, receiver) -> None:
    chain = _run(registry, receiver.graph).primary
    assert chain.architecture == "Single-conversion superheterodyne · LNA front-end"
