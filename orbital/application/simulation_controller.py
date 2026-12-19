"""Background simulation: debounced, coalesced, off the GUI thread.

* Every document change restarts a short debounce timer.
* When it fires, an immutable snapshot of the graph is sent to a worker object living
  in a dedicated ``QThread`` (queued signal).
* At most one simulation is in flight. Changes arriving meanwhile only mark the state
  dirty; a single follow-up run with the newest snapshot starts when the worker
  returns. Results therefore always arrive in revision order and the GUI never waits.
* "Paused" (the Run/Pause button) suspends automatic runs; edits accumulate and are
  simulated on resume.
"""

from __future__ import annotations

import logging
import traceback
from dataclasses import replace

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot

from orbital.application.document import DocumentController
from orbital.components.registry import ComponentRegistry
from orbital.engine.results import SimulationResult
from orbital.engine.simulation import SimulationRequest, Simulator
from orbital.engine.spectrum import SpectrumSettings

log = logging.getLogger(__name__)


class SimulationWorker(QObject):
    finished = Signal(object)  # SimulationResult
    failed = Signal(int, str)

    def __init__(self, registry: ComponentRegistry) -> None:
        super().__init__()
        self._simulator = Simulator(registry)

    @Slot(object)
    def run(self, request: SimulationRequest) -> None:
        try:
            self.finished.emit(self._simulator.run(request))
        except Exception as exc:  # report, never kill the worker thread
            log.debug("Simulation failure:\n%s", traceback.format_exc())
            self.failed.emit(request.revision, f"{type(exc).__name__}: {exc}")


class SimulationController(QObject):
    result_ready = Signal(object)  # SimulationResult
    state_changed = Signal()
    failed = Signal(str)
    _submit = Signal(object)

    def __init__(
        self,
        document: DocumentController,
        registry: ComponentRegistry,
        debounce_ms: int = 40,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self._thread = QThread()
        self._thread.setObjectName("orbital-simulation")
        self._worker = SimulationWorker(registry)
        self._worker.moveToThread(self._thread)
        self._submit.connect(self._worker.run, Qt.ConnectionType.QueuedConnection)
        self._worker.finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        self._worker.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.start()

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._dispatch)

        self._revision = 0
        self._in_flight = False
        self._dirty = False
        self._live = True
        self._spectrum = SpectrumSettings()
        self.latest: SimulationResult | None = None

        document.changed.connect(self.schedule)

    # ------------------------------------------------------------------ state

    @property
    def is_live(self) -> bool:
        return self._live

    @property
    def is_busy(self) -> bool:
        return self._in_flight

    @property
    def has_pending_changes(self) -> bool:
        return self._dirty

    @property
    def spectrum_settings(self) -> SpectrumSettings:
        return self._spectrum

    def set_debounce(self, milliseconds: int) -> None:
        self._timer.setInterval(max(0, milliseconds))

    def set_live(self, live: bool) -> None:
        if live == self._live:
            return
        self._live = live
        log.info("Simulation %s", "resumed (live)" if live else "paused")
        if live and self._dirty:
            self._dispatch()
        self.state_changed.emit()

    def set_spectrum_settings(self, settings: SpectrumSettings) -> None:
        if settings != self._spectrum:
            self._spectrum = settings
            self.schedule()

    def set_spectrum_probe(self, node_id: str | None) -> None:
        self.set_spectrum_settings(replace(self._spectrum, probe_node_id=node_id))

    # -------------------------------------------------------------- scheduling

    @Slot()
    def schedule(self) -> None:
        self._dirty = True
        if self._live:
            self._timer.start()
        self.state_changed.emit()

    def run_now(self) -> None:
        self._dirty = True
        self._timer.stop()
        self._dispatch()

    @Slot()
    def _dispatch(self) -> None:
        if not self._dirty or self._in_flight:
            return
        self._revision += 1
        self._dirty = False
        self._in_flight = True
        request = SimulationRequest(self._revision, self._document.graph.copy(), self._spectrum)
        self._submit.emit(request)
        self.state_changed.emit()

    @Slot(object)
    def _on_finished(self, result: SimulationResult) -> None:
        self._in_flight = False
        self.latest = result
        self.result_ready.emit(result)
        if self._dirty and self._live:
            self._timer.start()
        self.state_changed.emit()

    @Slot(int, str)
    def _on_failed(self, revision: int, message: str) -> None:
        self._in_flight = False
        log.error("Simulation %d failed: %s", revision, message)
        self.failed.emit(message)
        self.state_changed.emit()

    def shutdown(self) -> None:
        self._timer.stop()
        self._thread.quit()
        self._thread.wait(3000)
