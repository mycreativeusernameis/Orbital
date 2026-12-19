"""Composition root: creates and owns the application services (dependency injection).

The GUI receives an :class:`AppContext` instead of constructing services itself, so
tests can build a context with a temporary preferences file and no plugins.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from orbital.application.document import DocumentController
from orbital.application.logbridge import LogBridge, QtLogHandler
from orbital.application.preferences import PreferencesStore
from orbital.application.simulation_controller import SimulationController
from orbital.components.registry import ComponentRegistry

log = logging.getLogger(__name__)


def configure_logging(bridge: LogBridge | None = None, level: int = logging.INFO) -> None:
    """Route ``orbital.*`` records to stderr (warnings+) and to the GUI console."""
    root = logging.getLogger("orbital")
    root.setLevel(level)
    root.propagate = False
    for handler in list(root.handlers):
        root.removeHandler(handler)
    stderr = logging.StreamHandler(sys.stderr)
    stderr.setLevel(logging.WARNING)
    stderr.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(stderr)
    if bridge is not None:
        root.addHandler(QtLogHandler(bridge, level))


@dataclass
class AppContext:
    registry: ComponentRegistry
    document: DocumentController
    simulation: SimulationController
    preferences: PreferencesStore
    log_bridge: LogBridge

    @classmethod
    def create(cls, *, preferences_path: Path | None = None, include_plugins: bool = True) -> AppContext:
        bridge = LogBridge()
        configure_logging(bridge)
        registry = ComponentRegistry.with_builtin_components(include_plugins=include_plugins)
        preferences = PreferencesStore(preferences_path)
        document = DocumentController(registry)
        simulation = SimulationController(document, registry, preferences.value.recalculation_delay_ms)
        log.info("Component registry ready: %d component types", len(registry))
        return cls(registry, document, simulation, preferences, bridge)

    def shutdown(self) -> None:
        self.simulation.shutdown()
