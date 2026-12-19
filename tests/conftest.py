from __future__ import annotations

from collections.abc import Callable

import pytest

from orbital.components.registry import ComponentRegistry
from orbital.topology.connection import PortRef
from orbital.topology.graph import Node, TopologyGraph


@pytest.fixture(scope="session")
def registry() -> ComponentRegistry:
    return ComponentRegistry.with_builtin_components(include_plugins=False)


class GraphBuilder:
    """Terse helper to assemble test topologies."""

    def __init__(self, registry: ComponentRegistry) -> None:
        self.registry = registry
        self.graph = TopologyGraph(registry, name="test")

    def add(self, node_id: str, type_id: str, **params: object) -> str:
        definition = self.registry.get(type_id)
        values = definition.default_params()
        if params:
            values = values.with_values(**params)
        self.graph.add_node(Node(node_id, type_id, node_id.upper(), values, (0.0, 0.0)))
        return node_id

    def wire(self, source: str, target: str, source_port: str = "out", target_port: str = "in") -> None:
        self.graph.connect(PortRef(source, source_port), PortRef(target, target_port))

    def chain(self, *node_ids: str) -> None:
        for source, target in zip(node_ids, node_ids[1:], strict=False):
            self.wire(source, target)

    def lo(self, lo_id: str, mixer_id: str) -> None:
        self.wire(lo_id, mixer_id, "lo_out", "lo")


@pytest.fixture
def builder(registry: ComponentRegistry) -> Callable[[], GraphBuilder]:
    return lambda: GraphBuilder(registry)
