from __future__ import annotations

from orbital.core.issues import Severity
from orbital.topology.topology_validator import validate_topology


def _codes(graph, registry) -> dict[str, Severity]:
    return {issue.code: issue.severity for issue in validate_topology(graph, registry)}


def test_empty_topology(builder, registry) -> None:
    assert _codes(builder().graph, registry) == {"EMPTY": Severity.INFO}


def test_missing_source_is_an_error(builder, registry) -> None:
    b = builder()
    b.add("lna", "amp.lna")
    b.add("cbl", "passive.cable")
    b.chain("lna", "cbl")
    assert _codes(b.graph, registry)["NO_SOURCE"] is Severity.ERROR


def test_mixer_without_lo_in_signal_path(builder, registry) -> None:
    b = builder()
    b.add("ant", "antenna.rx")
    b.add("mix", "conv.mixer")
    b.chain("ant", "mix")
    issues = validate_topology(b.graph, registry)
    mixer_issue = next(i for i in issues if i.code == "MIXER_NO_LO")
    assert mixer_issue.severity is Severity.ERROR
    assert mixer_issue.node_ids == ("mix",)


def test_unconnected_and_off_path_nodes(builder, registry) -> None:
    b = builder()
    b.add("ant", "antenna.rx")
    b.add("lna", "amp.lna")
    b.add("amp", "amp.rf")
    b.add("cbl", "passive.cable")
    b.add("orphan", "passive.attenuator")
    b.chain("ant", "lna")
    b.chain("amp", "cbl")  # a fragment not fed by any antenna
    codes = _codes(b.graph, registry)
    assert codes["UNCONNECTED"] is Severity.WARNING
    assert codes["NOT_IN_SIGNAL_PATH"] is Severity.WARNING


def test_multiple_sources_reported(builder, registry) -> None:
    b = builder()
    b.add("ant1", "antenna.rx")
    b.add("ant2", "antenna.rx")
    b.add("l1", "amp.lna")
    b.add("l2", "amp.lna")
    b.chain("ant1", "l1")
    b.chain("ant2", "l2")
    assert _codes(b.graph, registry)["MULTIPLE_SOURCES"] is Severity.INFO


def test_probe_off_signal_path(builder, registry) -> None:
    b = builder()
    b.add("ant", "antenna.rx")
    b.add("lna", "amp.lna")
    b.add("amp", "amp.rf")
    b.add("sa", "inst.spectrum")
    b.chain("ant", "lna")
    b.wire("amp", "sa")
    assert _codes(b.graph, registry)["PROBE_OFF_PATH"] is Severity.WARNING
