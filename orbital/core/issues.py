"""Validation issues produced by the topology validator and the simulation engine."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    """Ordered so that ``max(severities)`` yields the worst one."""

    INFO = 0
    WARNING = 1
    ERROR = 2

    @property
    def label(self) -> str:
        return self.name.capitalize()


@dataclass(frozen=True, slots=True)
class Issue:
    """A single validation finding.

    Attributes:
        severity: How serious the finding is. ``ERROR`` prevents a chain from being
            fully analysed; ``WARNING`` flags a physically questionable configuration.
        code: Stable machine-readable identifier (e.g. ``"MIXER_NO_LO"``).
        message: One-line, user-facing description.
        node_ids: Graph nodes the issue refers to (used for canvas highlighting).
        connection_ids: Graph connections the issue refers to.
        hint: Optional suggestion on how to resolve the issue.
    """

    severity: Severity
    code: str
    message: str
    node_ids: tuple[str, ...] = ()
    connection_ids: tuple[str, ...] = ()
    hint: str = ""

    @property
    def key(self) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
        """Identity used to diff issue sets between simulation runs."""
        return (self.code, self.node_ids, self.connection_ids)


@dataclass(slots=True)
class IssueCollector:
    """Small helper to accumulate issues with a fluent API."""

    issues: list[Issue] = field(default_factory=list)

    def add(
        self,
        severity: Severity,
        code: str,
        message: str,
        *,
        nodes: Iterable[str] = (),
        connections: Iterable[str] = (),
        hint: str = "",
    ) -> None:
        self.issues.append(
            Issue(severity, code, message, tuple(nodes), tuple(connections), hint)
        )

    def error(self, code: str, message: str, **kwargs: object) -> None:
        self.add(Severity.ERROR, code, message, **kwargs)  # type: ignore[arg-type]

    def warning(self, code: str, message: str, **kwargs: object) -> None:
        self.add(Severity.WARNING, code, message, **kwargs)  # type: ignore[arg-type]

    def info(self, code: str, message: str, **kwargs: object) -> None:
        self.add(Severity.INFO, code, message, **kwargs)  # type: ignore[arg-type]

    def extend(self, issues: Iterable[Issue]) -> None:
        self.issues.extend(issues)


def worst_severity(issues: Iterable[Issue]) -> Severity | None:
    """Return the most severe level present, or ``None`` for an empty collection."""
    levels = [issue.severity for issue in issues]
    return max(levels) if levels else None
