"""Bridge from Python ``logging`` to the GUI console (thread-safe)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from orbital.core.issues import Severity


@dataclass(frozen=True, slots=True)
class LogEntry:
    timestamp: float
    severity: Severity
    source: str
    message: str
    node_ids: tuple[str, ...] = field(default=())


def severity_of(level: int) -> Severity:
    if level >= logging.ERROR:
        return Severity.ERROR
    if level >= logging.WARNING:
        return Severity.WARNING
    return Severity.INFO


class LogBridge(QObject):
    """Receives log entries from any thread and re-emits them in the GUI thread."""

    entry = Signal(object)  # LogEntry

    def post(self, severity: Severity, source: str, message: str, node_ids: tuple[str, ...] = ()) -> None:
        self.entry.emit(LogEntry(time.time(), severity, source, message, node_ids))


class QtLogHandler(logging.Handler):
    """``logging.Handler`` that forwards records to a :class:`LogBridge`.

    Qt queues cross-thread signal emissions automatically, so records produced by the
    simulation worker arrive safely in the GUI thread.
    """

    def __init__(self, bridge: LogBridge, level: int = logging.INFO) -> None:
        super().__init__(level)
        self._bridge = bridge

    def emit(self, record: logging.LogRecord) -> None:
        try:
            source = record.name.split(".")[1] if record.name.startswith("orbital.") else record.name
            message = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                message = f"{message} — {type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            self._bridge.post(severity_of(record.levelno), source, message)
        except Exception:  # never let logging crash the application
            self.handleError(record)
