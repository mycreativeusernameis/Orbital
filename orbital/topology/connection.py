"""Directed connections between component ports."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PortRef:
    """Reference to one port of one node."""

    node_id: str
    port: str

    def __str__(self) -> str:
        return f"{self.node_id}.{self.port}"


@dataclass(frozen=True, slots=True)
class Connection:
    """Directed edge from an output port (``source``) to an input port (``target``)."""

    id: str
    source: PortRef
    target: PortRef

    def touches(self, node_id: str) -> bool:
        return self.source.node_id == node_id or self.target.node_id == node_id
