from __future__ import annotations

import math
from dataclasses import fields

import pytest

from orbital.core.issues import Severity
from orbital.engine.metrics import frequency_plan_text
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.presets import DEFAULT_PRESET, PRESETS, load_preset


def _simulate(registry, key: str):
    return Simulator(registry).run(SimulationRequest(1, load_preset(key, registry)))


@pytest.mark.parametrize("key", [p.key for p in PRESETS])
def test_presets_simulate_cleanly(registry, key: str) -> None:
    result = _simulate(registry, key)
    assert result.error_count == 0, [i.message for i in result.issues]
    chain = result.primary
    assert chain.complete
    for field in fields(chain.kpis):
        value = getattr(chain.kpis, field.name)
        assert not isinstance(value, float) or math.isfinite(value), field.name
    assert result.spectrum is not None


def test_default_preset_is_dual_conversion(registry) -> None:
    assert DEFAULT_PRESET == "dual_conversion"
    result = _simulate(registry, DEFAULT_PRESET)
    chain = result.primary
    assert chain.architecture == "Dual-conversion superheterodyne · LNA front-end"
    assert frequency_plan_text(chain) == "11.725 GHz → 1.975 GHz → 70.000 MHz"
    assert result.warning_count == 0
    assert chain.kpis.composite_noise_figure_db < 1.0


def test_presets_tell_the_expected_story(registry) -> None:
    no_lna = _simulate(registry, "single_conversion").primary.kpis
    with_lna = _simulate(registry, "single_conversion_lna").primary.kpis
    lossy = _simulate(registry, "high_front_end_loss").primary
    cryo = _simulate(registry, "low_noise_receiver").primary.kpis

    assert no_lna.composite_noise_figure_db > 10.0 > with_lna.composite_noise_figure_db
    assert with_lna.output_snr_db - no_lna.output_snr_db > 15.0
    assert lossy.kpis.dominant_contributor_id == "tl1"
    assert lossy.kpis.composite_noise_figure_db == pytest.approx(4.64, abs=0.05)
    assert cryo.system_noise_temperature_k < 40.0
    assert cryo.g_over_t_db_k > 50.0


def test_no_lna_preset_flags_low_snr(registry) -> None:
    result = _simulate(registry, "single_conversion")
    assert any(i.code == "LOW_SNR" and i.severity is Severity.WARNING for i in result.issues)
