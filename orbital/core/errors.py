"""Exception hierarchy used across ORBITAL.

All domain errors derive from :class:`OrbitalError` so callers (e.g. the GUI)
can catch domain failures without swallowing programming errors.
"""

from __future__ import annotations


class OrbitalError(Exception):
    """Base class for every ORBITAL domain error."""


class UnitError(OrbitalError, ValueError):
    """A physical quantity is outside the domain of a conversion (e.g. log of ≤ 0)."""


class UnknownComponentError(OrbitalError, KeyError):
    """A component type id is not present in the registry."""

    def __init__(self, type_id: str) -> None:
        super().__init__(type_id)
        self.type_id = type_id

    def __str__(self) -> str:  # KeyError quotes its message; keep it readable.
        return f"Unknown component type '{self.type_id}'"


class TopologyError(OrbitalError):
    """An invalid mutation of the topology graph was requested."""


class ConnectionRejected(TopologyError):
    """A connection request violates a connection rule.

    ``reason`` is a short, user-facing explanation suitable for a tooltip.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SerializationError(OrbitalError):
    """A topology document could not be read or written."""
