"""Main window: assembles panels, owns actions and routes results to every view."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStatusBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from orbital import APP_NAME
from orbital.application.context import AppContext
from orbital.application.preferences import Preferences
from orbital.core.errors import OrbitalError
from orbital.core.formatting import format_duration
from orbital.core.issues import Severity
from orbital.engine.report import cascade_csv
from orbital.engine.results import SimulationResult
from orbital.gui.canvas.scene import TopologyScene
from orbital.gui.canvas.style import CanvasOptions
from orbital.gui.canvas.view import TopologyView
from orbital.gui.dialogs.info import AboutDialog, ShortcutsDialog
from orbital.gui.dialogs.settings import SettingsDialog
from orbital.gui.panels.console import HEADER_HEIGHT, BottomPanel
from orbital.gui.panels.inspector import Inspector
from orbital.gui.panels.library import ComponentLibrary
from orbital.gui.panels.metrics import MetricsPanel
from orbital.gui.theme import icons
from orbital.gui.theme.tokens import COLORS
from orbital.gui.widgets.appbar import AppBar
from orbital.gui.widgets.logo import logo_icon
from orbital.presets import DEFAULT_PRESET, PRESETS, load_preset, preset_info
from orbital.visualization.noise_chart import NoiseChart
from orbital.visualization.signal_chart import SignalChart
from orbital.visualization.spectrum import SpectrumAnalyzer

log = logging.getLogger(__name__)

FILE_FILTER = "ORBITAL receiver (*.orbital *.json);;All files (*)"
BUSY_INDICATOR_DELAY_MS = 160
QWIDGETSIZE_MAX = 16777215


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext, *, load_example: bool = True) -> None:
        super().__init__()
        self.ctx = context
        self.document = context.document
        self.simulation = context.simulation
        self._result: SimulationResult | None = None
        self._known_issues: dict[tuple, object] = {}
        self._bottom_size = 210
        self._selection_pending = False
        self._initial_layout_done = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(logo_icon())
        self.setMinimumSize(1180, 720)
        self.resize(1640, 1000)

        prefs = context.preferences.value
        self.canvas_options = CanvasOptions(
            show_grid=prefs.show_grid,
            snap_to_grid=prefs.snap_to_grid,
            grid_size=prefs.grid_size,
            animate_flow=prefs.animate_signal_flow,
            show_level_tags=prefs.show_level_tags,
            show_noise_meters=prefs.show_noise_meters,
        )
        self.scene = TopologyScene(self.document, self.canvas_options, self)
        self.view = TopologyView(self.scene)
        self.library = ComponentLibrary(context.registry)
        self.inspector = Inspector(self.document)
        self.metrics = MetricsPanel()
        self.spectrum = SpectrumAnalyzer()
        self.noise_chart = NoiseChart()
        self.signal_chart = SignalChart()
        self.bottom = BottomPanel()
        self.appbar = AppBar()

        self._busy_timer = QTimer(self)
        self._busy_timer.setSingleShot(True)
        self._busy_timer.setInterval(BUSY_INDICATOR_DELAY_MS)
        self._busy_timer.timeout.connect(self._update_status)

        self._create_actions()
        self._build_layout()
        self._build_status_bar()
        self._connect()
        self._apply_preferences(prefs, initial=True)
        self._update_title()
        self._update_status()
        if load_example:
            self.load_preset(DEFAULT_PRESET, confirm=False)

    # ================================================================== actions

    def _action(self, text: str, icon_name: str | None, slot, shortcut: str | QKeySequence.StandardKey | None = None,
                tip: str | None = None) -> QAction:
        action = QAction(text, self)
        if icon_name:
            action.setIcon(icons.icon(icon_name, COLORS.text_secondary, 18))
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        sequence = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        action.setToolTip(f"{tip or text}  ({sequence})" if sequence else (tip or text))
        action.triggered.connect(slot)
        self.addAction(action)
        return action

    def _create_actions(self) -> None:
        stack = self.document.undo_stack
        self.act_undo = stack.createUndoAction(self, "Undo")
        self.act_undo.setIcon(icons.icon("undo", COLORS.text_secondary, 18))
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo = stack.createRedoAction(self, "Redo")
        self.act_redo.setIcon(icons.icon("redo", COLORS.text_secondary, 18))
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")])
        for action in (self.act_undo, self.act_redo):
            self.addAction(action)

        self.act_new = self._action("New Receiver", "new", self._new, "Ctrl+N")
        self.act_open = self._action("Open…", "open", self._open, "Ctrl+O")
        self.act_save = self._action("Save", "save", self._save, "Ctrl+S")
        self.act_save_as = self._action("Save As…", None, self._save_as, "Ctrl+Shift+S")
        self.act_reset = self._action("Reset Example", "reset", lambda: self.load_preset(DEFAULT_PRESET),
                                      tip="Reload the dual-conversion example")
        self.act_run_now = self._action("Recalculate Now", "play", self.simulation.run_now, "F5")
        self.act_toggle_live = self._action("Pause / Resume", None,
                                            lambda: self._set_live(not self.simulation.is_live), "F6")
        self.act_settings = self._action("Settings", "settings", self._open_settings, "Ctrl+,")
        self.act_shortcuts = self._action("Keyboard Shortcuts", "keyboard", self._show_shortcuts, "F1")
        self.act_about = self._action(f"About {APP_NAME}", "about", lambda: AboutDialog(self).exec())
        self.act_quit = self._action("Quit", "quit", self.close, "Ctrl+Q")
        self.act_export = self._action("Export Cascade (CSV)…", "export", self._export_csv, "Ctrl+E")
        self.act_bottom = self._action("Toggle Bottom Panel", "panel-bottom",
                                       lambda: self.bottom.set_expanded(not self.bottom.expanded), "Ctrl+J")
        self.act_search = self._action("Search Components", "search", self.library.focus_search, "Ctrl+F")
        self.act_arrange = self._action("Auto-Arrange", "arrange", self.scene.arrange)
        self.act_fit = self._action("Fit to View", "fit", lambda: self.view.fit_content(animate=True))

    def _examples_button(self) -> QToolButton:
        button = QToolButton(self)
        button.setProperty("role", "text")
        button.setText("Examples")
        button.setIcon(icons.icon("layers", COLORS.text_secondary, 16))
        button.setIconSize(QSize(16, 16))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip("Load an example receiver")
        menu = QMenu(button)
        menu.setToolTipsVisible(True)
        for info in PRESETS:
            action = menu.addAction(f"{info.title}")
            action.setToolTip(info.summary)
            action.setStatusTip(info.summary)
            action.triggered.connect(lambda _checked=False, key=info.key: self.load_preset(key))
        menu.addSeparator()
        menu.addAction(self.act_reset)
        button.setMenu(menu)
        return button

    def _overflow_button(self) -> QToolButton:
        button = QToolButton(self)
        button.setIcon(icons.icon("menu", COLORS.text_secondary, 18))
        button.setIconSize(QSize(18, 18))
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip("More")
        menu = QMenu(button)
        for action in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            menu.addAction(action)
        menu.addSeparator()
        for action in (self.act_export, self.act_arrange, self.act_fit, self.act_bottom, self.act_search):
            menu.addAction(action)
        menu.addSeparator()
        for action in (self.act_run_now, self.act_toggle_live):
            menu.addAction(action)
        menu.addSeparator()
        for action in (self.act_settings, self.act_shortcuts, self.act_about):
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        for action in menu.actions():
            action.setShortcutVisibleInContextMenu(True)
        button.setMenu(menu)
        return button

    # =================================================================== layout

    def _build_layout(self) -> None:
        self.appbar.add_actions([
            [self.act_undo, self.act_redo],
            [self.act_new, self.act_open, self.act_save],
            [self._examples_button(), self._tool_for(self.act_reset)],
        ])
        self.appbar.add_run_button()
        self.appbar.add_actions([[self.act_settings, self._overflow_button()]])

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.appbar)

        self.body = QSplitter(Qt.Orientation.Horizontal)
        self.body.setChildrenCollapsible(False)
        self.body.setHandleWidth(1)
        self.library.setMinimumWidth(220)
        self.body.addWidget(self.library)

        self.center = QSplitter(Qt.Orientation.Vertical)
        self.center.setChildrenCollapsible(False)
        self.center.setHandleWidth(1)
        self.view.setMinimumHeight(260)
        self.center.addWidget(self.view)
        deck = QFrame()
        deck.setObjectName("analysisDeck")
        deck.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        deck.setStyleSheet(f"#analysisDeck {{ background: {COLORS.window}; }}")
        deck_layout = QHBoxLayout(deck)
        deck_layout.setContentsMargins(10, 10, 10, 10)
        deck_layout.setSpacing(10)
        deck_layout.addWidget(self.spectrum, 46)
        deck_layout.addWidget(self.noise_chart, 27)
        deck_layout.addWidget(self.signal_chart, 27)
        deck.setMinimumHeight(190)
        self.center.addWidget(deck)
        self.center.addWidget(self.bottom)
        self.center.setStretchFactor(0, 1)
        self.center.setStretchFactor(1, 0)
        self.center.setStretchFactor(2, 0)
        self.body.addWidget(self.center)

        right = QFrame()
        right.setProperty("role", "panel")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self.metrics)
        divider = QFrame()
        divider.setProperty("role", "divider")
        right_layout.addWidget(divider)
        right_layout.addWidget(self.inspector, 1)
        right.setMinimumWidth(320)
        self.body.addWidget(right)
        self.body.setStretchFactor(0, 0)
        self.body.setStretchFactor(1, 1)
        self.body.setStretchFactor(2, 0)
        layout.addWidget(self.body, 1)
        self.setCentralWidget(central)
        self.bottom.set_expanded(False)
        self.bottom.setMaximumHeight(HEADER_HEIGHT)

    def _apply_initial_sizes(self) -> None:
        width = max(self.body.width(), 1000)
        height = max(self.center.height(), 600)
        left, right = 240, 348
        self.body.setSizes([left, width - left - right, right])
        deck = max(min(int(height * 0.32), 320), 230)
        self.center.setSizes([height - deck - HEADER_HEIGHT, deck, HEADER_HEIGHT])

    def _tool_for(self, action: QAction) -> QToolButton:
        button = QToolButton(self)
        button.setDefaultAction(action)
        button.setIconSize(QSize(18, 18))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _build_status_bar(self) -> None:
        bar = QStatusBar(self)
        bar.setSizeGripEnabled(False)
        self._status_counts = QLabel()
        self._status_timing = QLabel()
        self._status_zoom = QLabel()
        for label in (self._status_counts, self._status_timing, self._status_zoom):
            bar.addPermanentWidget(label)
        self.setStatusBar(bar)

    # ============================================================== connections

    def _connect(self) -> None:
        doc = self.document
        self.scene.selectionChanged.connect(self._schedule_selection_sync)
        self.scene.node_double_clicked.connect(lambda _node_id: self.inspector.focus_label())
        self.scene.spectrum_point_requested.connect(self._show_in_analyzer)
        self.inspector.spectrum_point_requested.connect(self._show_in_analyzer)
        self.inspector.select_node_requested.connect(self._reveal_node)
        self.inspector.duplicate_requested.connect(self._duplicate)
        self.library.component_activated.connect(self.scene.add_component)
        self.view.load_example_requested.connect(lambda: self.load_preset(DEFAULT_PRESET, confirm=False))
        self.view.options_changed.connect(self._persist_canvas_toggles)
        self.view.zoom_changed.connect(lambda zoom: self._status_zoom.setText(f"Zoom {zoom * 100:.0f}%"))
        self.spectrum.settings_changed.connect(self.simulation.set_spectrum_settings)
        self.simulation.result_ready.connect(self._on_result)
        self.simulation.state_changed.connect(self._on_simulation_state)
        self.simulation.failed.connect(lambda message: self.view.show_notice(f"Simulation failed: {message}",
                                                                             Severity.ERROR))
        doc.metadata_changed.connect(self._update_title)
        doc.document_reset.connect(self.metrics.reset_baseline)
        doc.document_reset.connect(self._known_issues.clear)
        doc.changed.connect(self._update_counts)
        self.ctx.log_bridge.entry.connect(self.bottom.add_log)
        self.bottom.node_activated.connect(self._reveal_node)
        self.bottom.export_requested.connect(self._export_csv)
        self.bottom.expanded_changed.connect(self._on_bottom_toggled)
        self.appbar.title_clicked.connect(self._show_document_properties)
        self.appbar.run_toggled.connect(self._set_live)
        self.ctx.preferences.changed.connect(self._apply_preferences)

    # ================================================================== results

    def _on_result(self, result: SimulationResult) -> None:
        self._result = result
        graph = self.document.graph
        labels = {node.id: node.label for node in graph.nodes}
        names = {node.id: self.ctx.registry.get(node.type_id).display_name for node in graph.nodes}
        self.scene.apply_result(result)
        self.inspector.set_result(result)
        self.metrics.set_result(result)
        self.spectrum.set_result(result)
        self.noise_chart.set_result(result)
        self.signal_chart.set_result(result)
        self.bottom.set_result(result, labels, names)
        self._log_issue_changes(result)
        self._update_status()

    def _log_issue_changes(self, result: SimulationResult) -> None:
        current = {issue.key: issue for issue in result.issues}
        for key, issue in current.items():
            if key not in self._known_issues:
                level = {Severity.ERROR: logging.ERROR, Severity.WARNING: logging.WARNING}.get(issue.severity,
                                                                                               logging.INFO)
                log.log(level, issue.message)
        for key, issue in self._known_issues.items():
            if key not in current and getattr(issue, "severity", Severity.INFO) > Severity.INFO:
                log.info("Resolved: %s", getattr(issue, "message", key))
        self._known_issues = dict(current)

    # =================================================================== status

    def _on_simulation_state(self) -> None:
        if self.simulation.is_busy:
            if not self._busy_timer.isActive():
                self._busy_timer.start()
        else:
            self._busy_timer.stop()
            self._update_status()

    def _update_status(self) -> None:
        sim = self.simulation
        result = self._result
        if not sim.is_live:
            state, text = "paused", "Paused · edits pending" if sim.has_pending_changes else "Paused"
        elif sim.is_busy:
            state, text = "busy", "Computing…"
        elif result is not None and result.error_count:
            count = result.error_count
            state, text = "error", f"{count} error{'s' if count != 1 else ''}"
        elif result is not None:
            warnings = result.warning_count
            state = "live"
            text = "Live" + (f" · {warnings} warning{'s' if warnings != 1 else ''}" if warnings else "")
        else:
            state, text = "idle", "Starting…"
        self.appbar.status.set_status(state, text)
        if result is not None:
            self._status_timing.setText(f"Revision {result.revision} · solved in {format_duration(result.elapsed_s)}")
        self._update_counts()

    def _update_counts(self) -> None:
        graph = self.document.graph
        self._status_counts.setText(f"{len(graph)} components · {len(graph.connections)} connections")

    def _update_title(self) -> None:
        dirty = self.document.is_dirty
        self.appbar.set_title(self.document.title, dirty)
        # "[*]" is Qt's modified-marker placeholder; a literal one in the name is neutralised.
        title = self.document.title.replace("[*]", "[ * ]")
        self.setWindowTitle(f"{title}[*] — {APP_NAME}")
        self.setWindowModified(dirty)

    def _set_live(self, live: bool) -> None:
        self.simulation.set_live(live)
        self.appbar.set_live(live)
        self._update_status()
        self.view.show_notice("Live recalculation resumed" if live else "Recalculation paused: edits are queued",
                              Severity.INFO)

    # ================================================================ selection

    def _schedule_selection_sync(self) -> None:
        if not self._selection_pending:
            self._selection_pending = True
            QTimer.singleShot(0, self._sync_selection)

    def _sync_selection(self) -> None:
        self._selection_pending = False
        self.inspector.show_selection(self.scene.selected_node_ids(), self.scene.selected_connection_ids())

    def _reveal_node(self, node_id: str) -> None:
        if self.document.graph.has_node(node_id):
            self.scene.select_nodes([node_id])
            item = self.scene.node_item(node_id)
            if item is not None:
                self.view.ensureVisible(item.sceneBoundingRect(), 80, 80)

    def _duplicate(self, node_ids: list[str]) -> None:
        copies = self.document.duplicate(node_ids, offset=(40.0, 140.0))
        self.scene.select_nodes(copies)

    def _show_in_analyzer(self, node_id: str) -> None:
        self.spectrum.request_point(node_id)
        self.view.show_notice(f"Spectrum analyzer: {self.document.node_label(node_id)} output", Severity.INFO)

    def _show_document_properties(self) -> None:
        self.scene.clearSelection()
        self._sync_selection()

    # ============================================================ bottom panel

    def _on_bottom_toggled(self, expanded: bool) -> None:
        sizes = self.center.sizes()
        if expanded:
            self.bottom.setMaximumHeight(QWIDGETSIZE_MAX)
            extra = self._bottom_size - sizes[2]
            sizes[0] = max(sizes[0] - extra, 260)
            sizes[2] = self._bottom_size
        else:
            if sizes[2] > HEADER_HEIGHT + 20:
                self._bottom_size = sizes[2]
            self.bottom.setMaximumHeight(HEADER_HEIGHT)
            sizes[0] += sizes[2] - HEADER_HEIGHT
            sizes[2] = HEADER_HEIGHT
        self.center.setSizes(sizes)

    # ============================================================== preferences

    def _apply_preferences(self, prefs: Preferences, initial: bool = False) -> None:
        options = self.canvas_options
        options.show_grid = prefs.show_grid
        options.snap_to_grid = prefs.snap_to_grid
        options.grid_size = prefs.grid_size
        options.animate_flow = prefs.animate_signal_flow
        options.show_level_tags = prefs.show_level_tags
        options.show_noise_meters = prefs.show_noise_meters
        self.scene.set_options(options)
        self.view.sync_toggles()
        self.simulation.set_debounce(prefs.recalculation_delay_ms)
        self.spectrum.configure(points=prefs.spectrum_points, live_noise=prefs.spectrum_live_noise,
                                averaging=prefs.spectrum_averaging)
        if not initial:
            log.info("Settings applied")

    def _persist_canvas_toggles(self) -> None:
        store = self.ctx.preferences
        store.update(store.value.model_copy(update={
            "show_grid": self.canvas_options.show_grid,
            "snap_to_grid": self.canvas_options.snap_to_grid,
        }))

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.ctx.preferences.value, self)
        if dialog.exec():
            self.ctx.preferences.update(dialog.value())

    def _show_shortcuts(self) -> None:
        ShortcutsDialog(self).exec()

    # ================================================================== files

    def _confirm_discard(self) -> bool:
        if not self.document.is_dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Unsaved Changes")
        box.setText(f"Save changes to “{self.document.title}”?")
        box.setInformativeText("Your changes will be lost if you don't save them.")
        box.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                               | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        answer = box.exec()
        if answer == QMessageBox.StandardButton.Save:
            return self._save()
        return answer == QMessageBox.StandardButton.Discard

    def load_preset(self, key: str, *, confirm: bool = True) -> None:
        if confirm and not self._confirm_discard():
            return
        info = preset_info(key)
        self.document.load_graph(load_preset(key, self.ctx.registry))
        self.spectrum.request_point(None)
        log.info("Loaded example “%s”", info.title)

    def _new(self) -> None:
        if self._confirm_discard():
            self.document.new_document()
            log.info("New receiver")

    def _default_directory(self) -> str:
        if self.document.path is not None:
            return str(self.document.path.parent)
        return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())

    def _open(self) -> None:
        if not self._confirm_discard():
            return
        path, _filter = QFileDialog.getOpenFileName(self, "Open Receiver", self._default_directory(), FILE_FILTER)
        if not path:
            return
        try:
            self.document.open_file(Path(path))
        except (OrbitalError, OSError) as error:
            log.error("Could not open %s: %s", Path(path).name, error)
            QMessageBox.critical(self, "Open Failed", f"Could not open “{Path(path).name}”.\n\n{error}")

    def _save(self) -> bool:
        if self.document.path is None:
            return self._save_as()
        return self._write(self.document.path)

    def _save_as(self) -> bool:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", self.document.title).strip("_").lower() or "receiver"
        suggested = str(Path(self._default_directory()) / f"{slug}.orbital")
        path, _filter = QFileDialog.getSaveFileName(self, "Save Receiver", suggested, FILE_FILTER)
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() not in (".orbital", ".json"):
            target = target.with_suffix(".orbital")
        return self._write(target)

    def _write(self, path: Path) -> bool:
        try:
            self.document.save_file(path)
        except (OrbitalError, OSError) as error:
            log.error("Could not save %s: %s", path.name, error)
            QMessageBox.critical(self, "Save Failed", f"Could not save “{path.name}”.\n\n{error}")
            return False
        self.view.show_notice(f"Saved {path.name}", Severity.INFO)
        return True

    def _export_csv(self) -> None:
        chain = self._result.primary if self._result else None
        if chain is None:
            self.view.show_notice("Nothing to export: no analysable chain", Severity.WARNING)
            return
        slug = re.sub(r"[^A-Za-z0-9]+", "_", self.document.title).strip("_").lower() or "receiver"
        suggested = str(Path(self._default_directory()) / f"{slug}_cascade.csv")
        path, _filter = QFileDialog.getSaveFileName(self, "Export Cascade Table", suggested,
                                                    "CSV (*.csv);;All files (*)")
        if not path:
            return
        names = {node.id: self.ctx.registry.get(node.type_id).display_name for node in self.document.graph.nodes}
        try:
            Path(path).write_text(cascade_csv(chain, names), encoding="utf-8")
        except OSError as error:
            log.error("Export failed: %s", error)
            QMessageBox.critical(self, "Export Failed", str(error))
            return
        log.info("Exported cascade table to %s", Path(path).name)
        self.view.show_notice(f"Exported {Path(path).name}", Severity.INFO)

    # ================================================================ lifecycle

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._initial_layout_done:
            self._initial_layout_done = True
            QTimer.singleShot(0, self._apply_initial_sizes)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._confirm_discard():
            event.ignore()
            return
        self.ctx.shutdown()
        event.accept()
