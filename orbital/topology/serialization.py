"""JSON persistence of receiver topologies (validated with Pydantic).

File layout (``*.orbital``, UTF-8 JSON)::

    {
      "format": "orbital.topology",
      "version": 1,
      "name": "Dual Conversion Receiver",
      "description": "…",
      "nodes": [{"id": "lna1", "type": "amp.lna", "label": "LNA-1",
                 "position": [240.0, 0.0], "params": {"gain_db": 30.0, …}}],
      "connections": [{"id": "c1", "source": {"node": "ant1", "port": "out"},
                       "target": {"node": "lna1", "port": "in"}}]
    }

Parameters are validated by each component's own parameter model; connections are
re-checked against the graph's connection rules. Any violation raises
:class:`~orbital.core.errors.SerializationError` with a precise, user-facing message.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orbital.components.params import ParameterError
from orbital.components.registry import ComponentRegistry
from orbital.core.errors import SerializationError, TopologyError, UnknownComponentError
from orbital.topology.connection import Connection, PortRef
from orbital.topology.graph import Node, TopologyGraph

FORMAT_ID = "orbital.topology"
FORMAT_VERSION = 1
FILE_SUFFIX = ".orbital"


class PortRefModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node: str
    port: str


class NodeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    type: str
    label: str = Field(min_length=1)
    position: tuple[float, float] = (0.0, 0.0)
    params: dict[str, Any] = Field(default_factory=dict)


class ConnectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    source: PortRefModel
    target: PortRefModel


class TopologyDocument(BaseModel):
    model_config = ConfigDict(extra="ignore")
    format: Literal["orbital.topology"] = FORMAT_ID
    version: int = FORMAT_VERSION
    name: str = "Untitled Receiver"
    description: str = ""
    nodes: list[NodeModel] = Field(default_factory=list)
    connections: list[ConnectionModel] = Field(default_factory=list)


def graph_to_document(graph: TopologyGraph) -> TopologyDocument:
    return TopologyDocument(
        name=graph.name,
        description=graph.description,
        nodes=[
            NodeModel(
                id=node.id,
                type=node.type_id,
                label=node.label,
                position=(round(node.position[0], 2), round(node.position[1], 2)),
                params=node.params.to_json_dict(),
            )
            for node in graph
        ],
        connections=[
            ConnectionModel(
                id=c.id,
                source=PortRefModel(node=c.source.node_id, port=c.source.port),
                target=PortRefModel(node=c.target.node_id, port=c.target.port),
            )
            for c in graph.connections
        ],
    )


def graph_from_document(document: TopologyDocument, registry: ComponentRegistry) -> TopologyGraph:
    if document.version > FORMAT_VERSION:
        raise SerializationError(
            f"File format version {document.version} is newer than this ORBITAL build supports ({FORMAT_VERSION})."
        )
    graph = TopologyGraph(registry, name=document.name, description=document.description)
    for item in document.nodes:
        try:
            definition = registry.get(item.type)
        except UnknownComponentError:
            raise SerializationError(f"Component '{item.label}' uses unknown type '{item.type}'.") from None
        try:
            params = definition.parse_params(item.params)
        except ParameterError as exc:
            raise SerializationError(f"Component '{item.label}': {exc}") from exc
        try:
            graph.add_node(Node(item.id, item.type, item.label, params, item.position))
        except TopologyError as exc:
            raise SerializationError(str(exc)) from exc
    for item in document.connections:
        connection = Connection(
            item.id,
            PortRef(item.source.node, item.source.port),
            PortRef(item.target.node, item.target.port),
        )
        try:
            graph.add_connection(connection)
        except TopologyError as exc:
            raise SerializationError(
                f"Connection '{item.id}' ({connection.source} → {connection.target}) is invalid: {exc}"
            ) from exc
    return graph


def dumps(graph: TopologyGraph) -> str:
    return json.dumps(graph_to_document(graph).model_dump(mode="json"), indent=2, ensure_ascii=False)


def loads(text: str, registry: ComponentRegistry) -> TopologyGraph:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SerializationError(f"Not a valid JSON document (line {exc.lineno}: {exc.msg}).") from exc
    try:
        document = TopologyDocument.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise SerializationError(f"Invalid topology document at '{location}': {first.get('msg')}.") from exc
    return graph_from_document(document, registry)


def save(graph: TopologyGraph, path: str | Path) -> None:
    try:
        Path(path).write_text(dumps(graph) + "\n", encoding="utf-8")
    except OSError as exc:
        raise SerializationError(f"Could not write '{path}': {exc.strerror or exc}") from exc


def load(path: str | Path, registry: ComponentRegistry) -> TopologyGraph:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise SerializationError(f"Could not read '{path}': {exc.strerror or exc}") from exc
    return loads(text, registry)
