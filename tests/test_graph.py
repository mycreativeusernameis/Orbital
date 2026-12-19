from __future__ import annotations

import pytest

from orbital.core.errors import ConnectionRejected, TopologyError
from orbital.topology.connection import PortRef


def test_connection_rules(builder) -> None:
    b = builder()
    for node_id, type_id in [
        ("ant", "antenna.rx"),
        ("lna", "amp.lna"),
        ("cbl", "passive.cable"),
        ("mix", "conv.mixer"),
        ("lo", "osc.lo"),
        ("sa", "inst.spectrum"),
        ("pm", "inst.power"),
    ]:
        b.add(node_id, type_id)
    g = b.graph
    b.wire("ant", "lna")

    check = g.check_connection(PortRef("lna", "out"), PortRef("lna", "in"))
    assert not check and "itself" in check.reason
    assert not g.check_connection(PortRef("lna", "in"), PortRef("cbl", "out"))  # wrong direction
    assert "LO" in g.check_connection(PortRef("lo", "lo_out"), PortRef("cbl", "in")).reason
    assert "LO port" in g.check_connection(PortRef("cbl", "out"), PortRef("mix", "lo")).reason
    assert "already connected" in g.check_connection(PortRef("cbl", "out"), PortRef("lna", "in")).reason

    b.wire("lna", "cbl")
    # fan-out to a second non-tap input is rejected …
    assert "already feeds" in g.check_connection(PortRef("lna", "out"), PortRef("mix", "in")).reason
    # … but any number of probe taps are allowed
    b.wire("lna", "sa")
    b.wire("lna", "pm")
    b.lo("lo", "mix")
    with pytest.raises(ConnectionRejected):
        b.wire("lo", "mix", "lo_out", "lo")


def test_feedback_loops_are_prevented(builder) -> None:
    b = builder()
    for node_id in ("a1", "a2", "a3"):
        b.add(node_id, "amp.rf")
    b.chain("a1", "a2", "a3")
    check = b.graph.check_connection(PortRef("a3", "out"), PortRef("a1", "in"))
    assert not check and "feedback" in check.reason
    assert b.graph.topological_order() == ["a1", "a2", "a3"]
    assert b.graph.find_cycle() is None


def test_remove_node_removes_its_connections(builder) -> None:
    b = builder()
    b.add("ant", "antenna.rx")
    b.add("lna", "amp.lna")
    b.add("cbl", "passive.cable")
    b.chain("ant", "lna", "cbl")
    node, removed = b.graph.remove_node("lna")
    assert node.id == "lna"
    assert len(removed) == 2
    assert b.graph.connections == []
    with pytest.raises(TopologyError):
        b.graph.node("lna")


def test_ids_labels_and_copy_independence(builder) -> None:
    b = builder()
    b.add("lna1", "amp.lna")
    g = b.graph
    assert g.new_node_id("LNA") == "lna2"
    assert g.new_label("LNA1".upper()) == "LNA1-1"
    clone = g.copy()
    g.set_label("lna1", "Front-end")
    g.set_position("lna1", (10, 20))
    assert clone.node("lna1").label == "LNA1"
    assert clone.node("lna1").position == (0.0, 0.0)
    with pytest.raises(TopologyError):
        g.set_label("lna1", "   ")


def test_unknown_component_type_is_rejected(builder) -> None:
    b = builder()
    with pytest.raises(Exception, match="Unknown component type"):
        b.add("x", "does.not.exist")
