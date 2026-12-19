"""Cascade report, user-input parsing, compact formatting and canvas auto-layout."""

from __future__ import annotations

import csv
import io

import pytest

from orbital.components.lna import LnaParams
from orbital.components.params import (
    DB,
    GHZ,
    MHZ,
    Param,
    ParameterError,
    parse_frequency,
    parse_in_unit,
    split_number,
)
from orbital.core.formatting import format_frequency_compact
from orbital.engine.report import COLUMNS, cascade_csv, cascade_rows
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.presets import load_preset

# ----------------------------------------------------------------------------- report


@pytest.fixture(scope="module")
def dual_conversion_chain(registry):
    result = Simulator(registry).run(SimulationRequest(1, load_preset("dual_conversion", registry)))
    assert result.primary is not None
    return result.primary


def test_cascade_rows_start_at_antenna_and_follow_the_chain(dual_conversion_chain) -> None:
    chain = dual_conversion_chain
    rows = cascade_rows(chain, {"ant1": "Rx Antenna"})
    assert [r.point for r in rows] == list(range(len(chain.stages) + 1))
    assert rows[0].node_id == chain.source.node_id
    assert rows[0].component == "Rx Antenna"
    assert rows[0].gain_db is None and rows[0].cumulative_noise_figure_db is None
    assert [r.node_id for r in rows[1:]] == [s.node_id for s in chain.stages]
    # Contributions (antenna + every stage) add up to T_sys, i.e. 100 %.
    assert sum(r.contribution_k for r in rows) == pytest.approx(chain.kpis.system_noise_temperature_k, rel=1e-9)
    assert sum(r.contribution_percent for r in rows) == pytest.approx(100.0, rel=1e-9)
    last = rows[-1]
    assert last.cumulative_gain_db == pytest.approx(chain.kpis.total_gain_db)
    assert last.snr_db == pytest.approx(chain.kpis.output_snr_db)


def test_cascade_csv_is_machine_readable(dual_conversion_chain) -> None:
    text = cascade_csv(dual_conversion_chain)
    table, _, footer = text.partition("\n\n")
    parsed = list(csv.reader(io.StringIO(table)))
    assert parsed[0][0] == "#"
    assert parsed[0][3] == "Frequency (MHz)"
    assert len(parsed) == len(dual_conversion_chain.stages) + 2
    assert all(len(row) == len(COLUMNS) for row in parsed)
    gain_column = [c.header for c in COLUMNS].index("Cum. Gain")
    assert float(parsed[-1][gain_column]) == pytest.approx(dual_conversion_chain.kpis.total_gain_db, abs=1e-3)
    assert parsed[1][gain_column] == ""  # antenna row has no cumulative gain
    kpis = dict(row for row in csv.reader(io.StringIO(footer)) if row)
    assert float(kpis["Composite NF (dB)"]) == pytest.approx(
        dual_conversion_chain.kpis.composite_noise_figure_db, rel=1e-5
    )
    for row in parsed[1:]:
        for cell in row[3:]:
            if cell:
                float(cell)  # every numeric cell parses with a plain float()


# ----------------------------------------------------------------------------- parsing


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12", (12.0, "")),
        ("−3,5 dB", (-3.5, "dB")),
        ("+1e3Hz", (1000.0, "Hz")),
        (" .5 K ", (0.5, "K")),
    ],
)
def test_split_number(text: str, expected: tuple[float, str]) -> None:
    assert split_number(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "dB 3", "--1"])
def test_split_number_rejects_non_numbers(text: str) -> None:
    with pytest.raises(ParameterError):
        split_number(text)


@pytest.mark.parametrize(
    ("text", "default", "expected"),
    [
        ("11.7 GHz", GHZ, 11.7e9),
        ("70M", GHZ, 70e6),
        ("455 kHz", MHZ, 455e3),
        ("12", GHZ, 12e9),
        ("950 MHz", GHZ, 950e6),
        ("1.2g", MHZ, 1.2e9),
        ("10.6GHZ", MHZ, 10.6e9),
    ],
)
def test_parse_frequency(text: str, default, expected: float) -> None:
    assert parse_frequency(text, default) == pytest.approx(expected)


def test_parse_frequency_rejects_unknown_units() -> None:
    with pytest.raises(ParameterError, match="Unknown frequency unit"):
        parse_frequency("12 dB")


def test_parse_in_unit_checks_the_unit() -> None:
    assert parse_in_unit("3 dB", DB) == 3.0
    assert parse_in_unit("3", DB) == 3.0
    with pytest.raises(ParameterError, match="Unexpected unit"):
        parse_in_unit("5 dBm", DB)


def test_param_parse_applies_range_and_display_unit() -> None:
    gain = LnaParams.field("gain_db").spec
    assert isinstance(gain, Param)
    assert gain.parse("35") == 35.0
    with pytest.raises(ParameterError, match="must be between"):
        gain.parse("500")
    frequency = LnaParams.field("frequency_hz").spec
    assert isinstance(frequency, Param) and frequency.auto_prefix
    # A bare number is read in the unit currently shown for the existing value.
    assert frequency.parse("12", reference_si=11.7e9) == pytest.approx(12e9)
    assert frequency.parse("950", reference_si=70e6) == pytest.approx(950e6)
    assert frequency.parse("950 MHz", reference_si=11.7e9) == pytest.approx(950e6)
    with pytest.raises(ParameterError, match="must be between"):
        frequency.parse("950", reference_si=1.2e9)  # 950 GHz is out of range


# ----------------------------------------------------------------------------- formatting


@pytest.mark.parametrize(
    ("hz", "decimals", "expected"),
    [
        (11.7e9, 3, "11.7 GHz"),
        (70e6, 3, "70 MHz"),
        (10.6e9, 4, "10.6 GHz"),
        (9.75e9, 4, "9.75 GHz"),
        (455e3, 2, "455 kHz"),
        (36e6, 2, "36 MHz"),
        (1.2345e9, 2, "1.23 GHz"),
    ],
)
def test_format_frequency_compact(hz: float, decimals: int, expected: str) -> None:
    assert format_frequency_compact(hz, decimals) == expected


def test_format_frequency_compact_handles_missing_values() -> None:
    assert format_frequency_compact(None).endswith("Hz")
    assert format_frequency_compact(float("nan")).endswith("Hz")


# ----------------------------------------------------------------------------- layout


def test_auto_layout_orders_chain_left_to_right(registry) -> None:
    from orbital.gui.canvas.layout import auto_layout

    graph = load_preset("dual_conversion", registry)
    positions = auto_layout(graph)
    assert set(positions) == {node.id for node in graph.nodes}
    chain = ["ant1", "lna1", "mix1", "ifa1", "cbl1", "bpf1", "mix2", "ifa2", "bpf2"]
    xs = [positions[n][0] for n in chain]
    assert xs == sorted(xs) and len(set(xs)) == len(xs)
    assert len({positions[n][1] for n in chain}) == 1  # one row
    # Local oscillators sit below the mixer they drive.
    assert positions["lo1"][0] == positions["mix1"][0]
    assert positions["lo1"][1] > positions["mix1"][1]
    # Every node lands on the 20 px grid and nodes never overlap.
    for x, y in positions.values():
        assert x % 20 == 0 and y % 20 == 0
    assert len(set(positions.values())) == len(positions)
