from __future__ import annotations

import json

import pytest

from orbital.core.errors import SerializationError
from orbital.presets import PRESETS, load_preset, preset_text
from orbital.topology import serialization


@pytest.mark.parametrize("key", [p.key for p in PRESETS])
def test_round_trip_preserves_everything(registry, key: str) -> None:
    graph = load_preset(key, registry)
    restored = serialization.loads(serialization.dumps(graph), registry)
    assert restored.name == graph.name
    assert restored.description == graph.description
    assert [(n.id, n.type_id, n.label, n.position, n.params) for n in restored] == [
        (n.id, n.type_id, n.label, n.position, n.params) for n in graph
    ]
    assert restored.connections == graph.connections


def test_save_and_load_file(registry, tmp_path) -> None:
    graph = load_preset("dual_conversion", registry)
    path = tmp_path / "rx.orbital"
    serialization.save(graph, path)
    assert serialization.load(path, registry).name == graph.name


def _document(key: str = "single_conversion") -> dict:
    return json.loads(preset_text(key))


def test_rejects_unknown_component_type(registry) -> None:
    doc = _document()
    doc["nodes"][0]["type"] = "antenna.unknown"
    with pytest.raises(SerializationError, match="unknown type"):
        serialization.loads(json.dumps(doc), registry)


def test_rejects_out_of_range_parameter(registry) -> None:
    doc = _document()
    doc["nodes"][1]["params"]["loss_db"] = -5.0
    with pytest.raises(SerializationError, match="Insertion Loss"):
        serialization.loads(json.dumps(doc), registry)


def test_rejects_invalid_connection(registry) -> None:
    doc = _document()
    doc["connections"].append({"id": "bad", "source": {"node": "lo1", "port": "lo_out"},
                               "target": {"node": "cbl1", "port": "in"}})
    with pytest.raises(SerializationError, match="bad"):
        serialization.loads(json.dumps(doc), registry)


def test_rejects_malformed_documents(registry) -> None:
    with pytest.raises(SerializationError, match="JSON"):
        serialization.loads("{not json", registry)
    with pytest.raises(SerializationError, match="Invalid topology document"):
        serialization.loads(json.dumps({"format": "something.else"}), registry)
    doc = _document()
    doc["version"] = 99
    with pytest.raises(SerializationError, match="newer"):
        serialization.loads(json.dumps(doc), registry)
    with pytest.raises(SerializationError, match="Could not read"):
        serialization.load("/nonexistent/path/x.orbital", registry)
