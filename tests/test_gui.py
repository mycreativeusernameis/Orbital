"""End-to-end GUI tests (offscreen): every interaction goes through real widgets/APIs.

They verify that edits made in the GUI propagate through the document, the worker
thread and back into the KPI dashboard, canvas, inspector and charts.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from orbital.application.context import AppContext  # noqa: E402
from orbital.application.preferences import Preferences  # noqa: E402
from orbital.gui.canvas.analysis import WireState  # noqa: E402
from orbital.gui.canvas.scene import COMPONENT_MIME  # noqa: E402
from orbital.gui.dialogs.settings import SettingsDialog  # noqa: E402
from orbital.gui.main_window import MainWindow  # noqa: E402
from orbital.gui.panels.inspector import ConnectionPage, DocumentPage, NodePage  # noqa: E402
from orbital.gui.theme import apply_theme  # noqa: E402
from orbital.gui.widgets.editors import QuantityEdit  # noqa: E402
from orbital.presets import PRESETS  # noqa: E402
from orbital.topology.connection import PortRef  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication(["orbital-tests"])
    apply_theme(instance)  # type: ignore[arg-type]
    return instance  # type: ignore[return-value]


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition not reached in time")


@pytest.fixture
def window(app: QApplication, tmp_path) -> Iterator[MainWindow]:
    context = AppContext.create(preferences_path=tmp_path / "preferences.json", include_plugins=False)
    main = MainWindow(context)
    main.resize(1600, 960)
    main.show()
    wait_until(lambda: main._result is not None)  # noqa: SLF001
    yield main
    context.document.undo_stack.setClean()
    main.close()
    QApplication.processEvents()


def settle(window: MainWindow) -> None:
    """Wait for the debounced recalculation triggered by the last edit."""
    sim = window.simulation
    wait_until(lambda: not sim.has_pending_changes and not sim.is_busy)
    QApplication.processEvents()


def test_startup_loads_example_with_live_results(window: MainWindow) -> None:
    assert len(window.document.graph) == 13
    assert window.metrics.value_of("nf") == "0.62"
    assert window.metrics.value_of("gain") == "65.00"
    assert window.scene.node_item("lna1") is not None
    # Wires of the analysed chain are drawn as active signal paths, LO drives as LO.
    assert window.scene.wire_item("c1").state is WireState.ACTIVE
    lo_wires = [w for w in window.document.graph.connections if w.source.node_id == "lo1"]
    assert window.scene.wire_item(lo_wires[0].id).state is WireState.LO


def test_inspector_edit_recalculates_and_undo_restores(window: MainWindow) -> None:
    window.scene.select_nodes(["lna1"])
    window._sync_selection()  # noqa: SLF001
    page = window.inspector._page  # noqa: SLF001
    assert isinstance(page, NodePage)
    gain_row = page._rows["gain_db"]  # noqa: SLF001
    editor = gain_row.editor
    assert isinstance(editor, QuantityEdit)
    editor.setText("35 dB")
    editor.setModified(True)
    editor.editingFinished.emit()
    settle(window)
    wait_until(lambda: window.metrics.value_of("gain") == "68.00")
    window.document.undo_stack.undo()
    settle(window)
    wait_until(lambda: window.metrics.value_of("gain") == "65.00")


def test_invalid_input_is_rejected_with_message(window: MainWindow) -> None:
    window.scene.select_nodes(["lna1"])
    window._sync_selection()  # noqa: SLF001
    page = window.inspector._page  # noqa: SLF001
    row = page._rows["noise_figure_db"]  # noqa: SLF001
    row.editor.setText("-4")
    row.editor.setModified(True)
    row.editor.editingFinished.emit()
    assert row._error.isVisibleTo(row)  # noqa: SLF001
    assert "Noise Figure" in row._error.text()  # noqa: SLF001
    assert window.document.graph.node("lna1").params.noise_figure_db == pytest.approx(0.6)


def test_linked_noise_temperature_edit_sets_noise_figure(window: MainWindow) -> None:
    window.scene.select_nodes(["lna1"])
    window._sync_selection()  # noqa: SLF001
    page = window.inspector._page  # noqa: SLF001
    linked = [w for w in page.findChildren(QuantityEdit) if w.text().endswith(" K")]
    assert linked, "noise temperature editor missing"
    linked[0].setText("75")
    linked[0].setModified(True)
    linked[0].editingFinished.emit()
    nf = window.document.graph.node("lna1").params.noise_figure_db
    assert nf == pytest.approx(10 * __import__("math").log10(1 + 75 / 290), abs=1e-9)


def test_insert_on_wire_shifts_downstream_and_retunes(window: MainWindow) -> None:
    graph = window.document.graph
    before = graph.node("ifa2").position
    connection = next(c for c in graph.connections if c.source.node_id == "mix2" and c.target.node_id == "ifa2")
    node_id = window.scene.insert_on_connection("passive.bpf", connection.id)
    assert node_id is not None
    assert graph.node("ifa2").position[0] == before[0] + 200
    # The inserted filter was tuned to the 70 MHz carrier travelling on that wire.
    assert graph.node(node_id).params.center_frequency_hz == pytest.approx(70e6)
    settle(window)
    assert window._result.primary.stage_for(node_id) is not None  # noqa: SLF001
    window.document.undo_stack.undo()
    assert not graph.has_node(node_id)
    assert graph.node("ifa2").position == before


def test_wire_drag_connect_reroute_and_disconnect(window: MainWindow) -> None:
    scene = window.scene
    graph = window.document.graph
    # Drag the connected IN port of IFA-1 away into empty space → disconnect.
    port = scene.node_item("ifa1").ports["in"]
    scene.begin_wire(port, port.anchor())
    scene.update_wire(QPointF(5000, 5000))
    scene.end_wire(QPointF(5000, 5000))
    assert graph.driver_of(PortRef("ifa1", "in")) is None
    settle(window)
    assert window._result.error_count == 0  # noqa: SLF001
    assert any(i.code == "UNCONNECTED" or i.code == "NOT_IN_SIGNAL_PATH" for i in window._result.issues)  # noqa: SLF001
    # Connect MIX-1 out → IFA-1 in again by dragging from the output port.
    source = scene.node_item("mix1").ports["out"]
    target = scene.node_item("ifa1").ports["in"]
    scene.begin_wire(source, source.anchor())
    scene.update_wire(target.anchor())
    scene.end_wire(target.anchor())
    assert graph.driver_of(PortRef("ifa1", "in")) is not None
    # An invalid target (LO port from a signal output) is rejected.
    lo_port = scene.node_item("mix2").ports["lo"]
    count = len(graph.connections)
    scene.begin_wire(source, source.anchor())
    scene.end_wire(lo_port.anchor())
    assert len(graph.connections) == count


def test_delete_duplicate_and_undo(window: MainWindow) -> None:
    graph = window.document.graph
    window.scene.select_nodes(["cbl1"])
    window.scene.delete_selection()
    assert not graph.has_node("cbl1")
    settle(window)
    assert window._result.primary.complete is False or window._result.primary.stages[-1].node_id == "ifa1"  # noqa: SLF001
    window.document.undo_stack.undo()
    assert graph.has_node("cbl1")
    window.scene.select_nodes(["lna1"])
    window.scene.duplicate_selection()
    assert len(graph) == 14
    window.document.undo_stack.undo()
    assert len(graph) == 13


def test_pause_queues_edits_until_resumed(window: MainWindow) -> None:
    window._set_live(False)  # noqa: SLF001
    revision = window._result.revision  # noqa: SLF001
    window.document.set_parameter("lna1", "gain_db", 40.0)
    for _ in range(30):
        QApplication.processEvents()
        time.sleep(0.005)
    assert window._result.revision == revision  # noqa: SLF001
    assert window.appbar.status._state == "paused"  # noqa: SLF001
    window._set_live(True)  # noqa: SLF001
    wait_until(lambda: window._result.revision > revision)  # noqa: SLF001
    wait_until(lambda: window.metrics.value_of("gain") == "73.00")  # KPI tiles tween


def test_spectrum_point_selection(window: MainWindow) -> None:
    window._show_in_analyzer("lna1")  # noqa: SLF001
    wait_until(lambda: window._result.spectrum.point_label == "LNA-1 output")  # noqa: SLF001
    assert window._result.spectrum.carrier_frequency_hz == pytest.approx(11.725e9)  # noqa: SLF001


def test_selection_pages(window: MainWindow) -> None:
    window.scene.clearSelection()
    window._sync_selection()  # noqa: SLF001
    assert isinstance(window.inspector._page, DocumentPage)  # noqa: SLF001
    wire = window.scene.wire_item("c2")
    wire.setSelected(True)
    window._sync_selection()  # noqa: SLF001
    assert isinstance(window.inspector._page, ConnectionPage)  # noqa: SLF001


def test_every_preset_loads_in_the_gui(window: MainWindow) -> None:
    for info in PRESETS:
        window.load_preset(info.key, confirm=False)
        settle(window)
        result = window._result  # noqa: SLF001
        assert result is not None and result.primary is not None, info.key
        assert window.metrics.value_of("nf") != "—"
        assert len(window.scene.node_items()) == len(window.document.graph)


def test_empty_document_shows_empty_state(window: MainWindow) -> None:
    window.document.new_document()
    settle(window)
    assert window.view.empty_state.isVisibleTo(window.view)
    assert window.metrics.value_of("nf") == "—"
    window.view.empty_state.load_example.emit()
    settle(window)
    assert len(window.document.graph) == 13


def test_save_and_reopen_round_trip(window: MainWindow, tmp_path) -> None:
    path = tmp_path / "receiver.orbital"
    window.document.set_parameter("lna1", "gain_db", 33.0)
    window.document.save_file(path)
    assert not window.document.is_dirty
    window.document.new_document()
    window.document.open_file(path)
    assert window.document.graph.node("lna1").params.gain_db == pytest.approx(33.0)


def test_settings_dialog_round_trip(app: QApplication) -> None:
    preferences = Preferences(grid_size=40, spectrum_points=1601, animate_signal_flow=False)
    dialog = SettingsDialog(preferences)
    assert dialog.value() == preferences


def test_auto_arrange_produces_grid_positions(window: MainWindow) -> None:
    graph = window.document.graph
    graph_positions = {n.id: n.position for n in graph.nodes}
    window.scene.arrange()
    for node in graph.nodes:
        x, y = node.position
        assert x % 20 == 0 and y % 20 == 0
    assert {n.id: n.position for n in graph.nodes} == graph_positions  # presets are already tidy


def _drag_component(window: MainWindow, type_id: str, viewport_pos: QPoint, *, drop: bool = True) -> None:
    """Deliver the same drag/drop event sequence a library drag produces."""
    viewport = window.view.viewport()
    mime = QMimeData()
    mime.setData(COMPONENT_MIME, type_id.encode("utf-8"))
    copy = Qt.DropAction.CopyAction
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    point = QPointF(viewport_pos)
    enter = QDragEnterEvent(point, copy, mime, left, none)
    QApplication.sendEvent(viewport, enter)
    assert enter.isAccepted()
    QApplication.sendEvent(viewport, QDragMoveEvent(point, copy, mime, left, none))
    if drop:
        QApplication.sendEvent(viewport, QDropEvent(QPointF(viewport_pos), copy, mime, left, none))
    QApplication.processEvents()


def test_drop_from_library_onto_wire_inserts_and_retunes(window: MainWindow) -> None:
    graph = window.document.graph
    wire = window.scene.wire_item("c2")  # LNA-1 → MIX-1 at 11.725 GHz
    position = window.view.mapFromScene(wire.mapToScene(wire.midpoint()))
    _drag_component(window, "passive.bpf", position, drop=False)
    assert window.scene._insert_target is wire  # noqa: SLF001 - highlighted while hovering
    viewport = window.view.viewport()
    mime = QMimeData()
    mime.setData(COMPONENT_MIME, b"passive.bpf")
    QApplication.sendEvent(viewport, QDropEvent(QPointF(position), Qt.DropAction.CopyAction, mime,
                                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    new_ids = [n.id for n in graph.nodes if n.type_id == "passive.bpf" and n.id not in ("bpf1", "bpf2")]
    assert len(new_ids) == 1
    new_id = new_ids[0]
    assert graph.driver_of(PortRef(new_id, "in")).source.node_id == "lna1"
    assert graph.driver_of(PortRef("mix1", "in")).source.node_id == new_id  # the mixer's RF port
    assert graph.node(new_id).params.center_frequency_hz == pytest.approx(11.725e9)
    settle(window)
    assert window._result.primary.stage_for(new_id) is not None  # noqa: SLF001
    window.document.undo_stack.undo()  # one undo step reverts the whole insertion
    assert not graph.has_node(new_id)
    assert graph.driver_of(PortRef("mix1", "in")).source.node_id == "lna1"


def test_drop_on_empty_canvas_adds_a_snapped_component(window: MainWindow) -> None:
    graph = window.document.graph
    count = len(graph)
    window.view.centerOn(QPointF(-1500, -1500))
    QApplication.processEvents()
    empty = window.view.mapFromScene(QPointF(-1500, -1500))
    _drag_component(window, "amp.lna", empty)
    assert len(graph) == count + 1
    node = next(n for n in graph.nodes if n.id not in {"ant1", "lna1", "mix1", "ifa1", "cbl1", "bpf1", "mix2",
                                                       "ifa2", "bpf2", "lo1", "lo2", "pm1", "sa1"})
    x, y = node.position
    assert x % 20 == 0 and y % 20 == 0
    assert window.scene.node_item(node.id).isSelected()


def test_drag_of_unknown_payload_is_refused(window: MainWindow) -> None:
    viewport = window.view.viewport()
    mime = QMimeData()
    mime.setText("not a component")
    enter = QDragEnterEvent(QPointF(200, 200), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(viewport, enter)
    assert not enter.isAccepted()
