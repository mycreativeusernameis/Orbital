"""Collapsible bottom panel: event console, problems list and cascade table."""

from __future__ import annotations

import time
from collections import deque
from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QStackedWidget,
    QTableView,
    QTabBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from orbital.application.logbridge import LogEntry
from orbital.core.formatting import format_number
from orbital.core.issues import Severity
from orbital.engine.report import COLUMNS, CascadeRow, cascade_rows
from orbital.engine.results import ChainResult, SimulationResult
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import mono_font, ui_font
from orbital.gui.theme.tokens import COLORS

HEADER_HEIGHT = 34
_SEVERITY = {
    Severity.INFO: (COLORS.blue_soft, "info", "INFO"),
    Severity.WARNING: (COLORS.amber, "warning", "WARN"),
    Severity.ERROR: (COLORS.red, "error", "ERROR"),
}


class ConsoleView(QPlainTextEdit):
    MAX_ENTRIES = 2000

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font(12))
        self.setMaximumBlockCount(self.MAX_ENTRIES)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setStyleSheet(f"QPlainTextEdit {{ background: {COLORS.surface_1}; border: none; padding: 6px 10px; }}")
        self._entries: deque[LogEntry] = deque(maxlen=self.MAX_ENTRIES)
        self._minimum = Severity.INFO

    def add_entry(self, entry: LogEntry) -> None:
        self._entries.append(entry)
        if entry.severity >= self._minimum:
            self._append(entry)

    def set_minimum_severity(self, severity: Severity) -> None:
        self._minimum = severity
        self.clear()
        for entry in self._entries:
            if entry.severity >= severity:
                self._append(entry)

    def clear_entries(self) -> None:
        self._entries.clear()
        self.clear()

    def _append(self, entry: LogEntry) -> None:
        color, _icon, tag = _SEVERITY[entry.severity]
        stamp = time.strftime("%H:%M:%S", time.localtime(entry.timestamp)) + f".{int(entry.timestamp * 1000) % 1000:03d}"
        self.appendHtml(
            f"<span style='color:{COLORS.text_disabled}'>{stamp}</span>&nbsp;&nbsp;"
            f"<span style='color:{color}'>{tag:<5}</span>&nbsp;&nbsp;"
            f"<span style='color:{COLORS.text_muted}'>{escape(entry.source):<10}</span>&nbsp;&nbsp;"
            f"<span style='color:{COLORS.text if entry.severity else COLORS.text_secondary}'>"
            f"{escape(entry.message)}</span>"
        )
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())


class ProblemsView(QTreeWidget):
    node_activated = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setColumnCount(4)
        self.setHeaderLabels(["Severity", "Message", "Components", "Code"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.setStyleSheet(
            f"QTreeWidget {{ background: {COLORS.surface_1}; font-size: 12px; }}"
            f"QTreeWidget::item {{ padding: 4px 2px; border-bottom: 1px solid {COLORS.border}; }}"
            f"QTreeWidget::item:selected {{ background: {COLORS.surface_3}; color: {COLORS.text}; }}"
        )
        self.itemDoubleClicked.connect(self._activate)
        self._key: tuple = ()

    def set_result(self, result: SimulationResult, labels: dict[str, str]) -> None:
        key = tuple(issue.key for issue in result.issues)
        if key == self._key:
            return
        self._key = key
        self.clear()
        for issue in result.issues:
            color, icon_name, _tag = _SEVERITY[issue.severity]
            item = QTreeWidgetItem([
                issue.severity.label,
                issue.message + (f"  —  {issue.hint}" if issue.hint else ""),
                ", ".join(labels.get(n, n) for n in issue.node_ids),
                issue.code,
            ])
            item.setIcon(0, icons.icon(icon_name, color, 14))
            item.setForeground(0, QColor(color))
            item.setForeground(2, QColor(COLORS.text_secondary))
            item.setForeground(3, QColor(COLORS.text_muted))
            item.setData(0, Qt.ItemDataRole.UserRole, issue.node_ids[0] if issue.node_ids else "")
            item.setToolTip(1, issue.message + (f"\n{issue.hint}" if issue.hint else ""))
            self.addTopLevelItem(item)

    def _activate(self, item: QTreeWidgetItem, _column: int) -> None:
        node_id = item.data(0, Qt.ItemDataRole.UserRole)
        if node_id:
            self.node_activated.emit(node_id)


class CascadeModel(QAbstractTableModel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[CascadeRow] = []
        self._dominant = ""

    def set_chain(self, chain: ChainResult | None, names: dict[str, str]) -> None:
        self.beginResetModel()
        self._rows = cascade_rows(chain, names) if chain is not None else []
        self._dominant = chain.kpis.dominant_contributor_id if chain is not None else ""
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal:
            column = COLUMNS[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return f"{column.header} ({column.unit})" if column.unit else column.header
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter) if column.numeric \
                    else int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = COLUMNS[index.column()]
        value = column.value(row)
        if role == Qt.ItemDataRole.DisplayRole:
            if value is None:
                return "—"
            if column.numeric and isinstance(value, float):
                return format_number(value, column.decimals)
            return str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter) if column.numeric \
                else int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole:
            if column.header in ("ΔT_sys", "Share") and row.node_id == self._dominant:
                return QColor(COLORS.violet_soft)
            if column.header == "Signal":
                return QColor(COLORS.cyan)
            if column.header == "SNR":
                return QColor(COLORS.emerald)
            if column.header in ("Stage",):
                return QColor(COLORS.text)
            return QColor(COLORS.text_secondary)
        if role == Qt.ItemDataRole.FontRole and column.header == "Stage":
            font = ui_font(12, QFont.Weight.DemiBold)
            return font
        return None


class CascadeView(QTableView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model_ = CascadeModel(self)
        self.setModel(self.model_)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(26)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        header.setHighlightSections(False)


class BottomPanel(QFrame):
    """Tabbed Console / Problems / Cascade with a collapse toggle."""

    expanded_changed = Signal(bool)
    node_activated = Signal(str)
    export_requested = Signal()

    CONSOLE, PROBLEMS, CASCADE = range(3)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._expanded = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(self)
        header.setFixedHeight(HEADER_HEIGHT)
        header.setStyleSheet(f"background: {COLORS.surface_1}; border-bottom: 1px solid {COLORS.border};")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(6, 0, 8, 0)
        header_layout.setSpacing(4)
        self.tabs = QTabBar(header)
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setStyleSheet(
            "QTabBar::tab { padding: 8px 12px 7px 12px; font-size: 12px; }"
        )
        self.tabs.addTab(icons.icon("terminal", COLORS.text_muted, 14), "Console")
        self.tabs.addTab(icons.icon("warning", COLORS.text_muted, 14), "Problems")
        self.tabs.addTab(icons.icon("table", COLORS.text_muted, 14), "Cascade")
        self.tabs.tabBarClicked.connect(self._on_tab_clicked)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        header_layout.addWidget(self.tabs)
        header_layout.addStretch(1)

        self._filter = QComboBox(header)
        self._filter.addItems(["All messages", "Warnings & errors", "Errors only"])
        self._filter.setFixedWidth(150)
        self._filter.currentIndexChanged.connect(
            lambda index: self.console.set_minimum_severity((Severity.INFO, Severity.WARNING, Severity.ERROR)[index])
        )
        header_layout.addWidget(self._filter)
        self._clear = self._tool("clear", "Clear console")
        self._clear.clicked.connect(lambda: self.console.clear_entries())
        header_layout.addWidget(self._clear)
        self._export = self._tool("export", "Export cascade table as CSV  (Ctrl+E)")
        self._export.clicked.connect(self.export_requested)
        header_layout.addWidget(self._export)
        self._toggle = self._tool("chevron-down", "Collapse panel  (Ctrl+J)")
        self._toggle.clicked.connect(lambda: self.set_expanded(not self._expanded))
        header_layout.addWidget(self._toggle)
        layout.addWidget(header)

        self.stack = QStackedWidget(self)
        self.console = ConsoleView()
        self.problems = ProblemsView()
        self.problems.node_activated.connect(self.node_activated)
        self.cascade = CascadeView()
        self.stack.addWidget(self.console)
        self.stack.addWidget(self.problems)
        self.stack.addWidget(self.cascade)
        layout.addWidget(self.stack, 1)
        self._on_tab_changed(0)

    @staticmethod
    def _tool(icon_name: str, tip: str) -> QToolButton:
        button = QToolButton()
        button.setIcon(icons.icon(icon_name, size=16))
        button.setIconSize(QSize(16, 16))
        button.setToolTip(tip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self.stack.setVisible(expanded)
        self._toggle.setIcon(icons.icon("chevron-down" if expanded else "chevron-up", size=16))
        self._toggle.setToolTip(("Collapse" if expanded else "Expand") + " panel  (Ctrl+J)")
        self._sync_controls()
        self.expanded_changed.emit(expanded)

    def show_tab(self, index: int) -> None:
        self.tabs.setCurrentIndex(index)
        self.set_expanded(True)

    def _on_tab_clicked(self, _index: int) -> None:
        self.set_expanded(True)

    def _on_tab_changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if not self._expanded:
            self.set_expanded(True)
        self._sync_controls()

    def _sync_controls(self) -> None:
        index = self.tabs.currentIndex()
        self._filter.setVisible(self._expanded and index == self.CONSOLE)
        self._clear.setVisible(self._expanded and index == self.CONSOLE)
        self._export.setVisible(self._expanded and index == self.CASCADE)

    def add_log(self, entry: LogEntry) -> None:
        self.console.add_entry(entry)

    def set_result(self, result: SimulationResult, labels: dict[str, str], names: dict[str, str]) -> None:
        self.problems.set_result(result, labels)
        errors, warnings = result.error_count, result.warning_count
        count = errors + warnings
        text = f"Problems  {count}" if count else "Problems"
        self.tabs.setTabText(self.PROBLEMS, text)
        color, icon_name = (COLORS.red, "error") if errors else ((COLORS.amber, "warning") if warnings
                                                                 else (COLORS.text_muted, "ok"))
        self.tabs.setTabIcon(self.PROBLEMS, icons.icon(icon_name, color, 14))
        self.cascade.model_.set_chain(result.primary, names)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, HEADER_HEIGHT)

