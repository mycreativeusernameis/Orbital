"""Property inspector.

Editors are generated from each component's parameter metadata (``Param`` / ``Choice``
markers), so new components need no inspector code. Besides parameters the inspector
shows live analysis of the selection, an editable frequency plan for mixers (RF, LO
and IF — LO/IF edits retune the connected oscillator), issues, and actions.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFocusEvent, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from orbital.application.document import DocumentController
from orbital.components.base import ComponentDefinition, ComponentRole, PortKind
from orbital.components.params import (
    Choice,
    DisplayUnit,
    Param,
    ParameterError,
    ParamField,
    auto_frequency_unit,
    parse_frequency,
    parse_in_unit,
)
from orbital.core.formatting import (
    format_db,
    format_dbm,
    format_frequency,
    format_number,
    format_percent,
    format_temperature,
)
from orbital.core.issues import Issue, Severity
from orbital.engine.results import ChainResult, SimulationResult, StageResult
from orbital.engine.stage import ConversionMode
from orbital.gui.canvas.symbols import symbol_pixmap
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import caption_font, mono_font, ui_font
from orbital.gui.theme.tokens import COLORS, NOISE_COLOR, SIGNAL_COLOR, category_color, rgba
from orbital.gui.widgets.editors import EditorRow, QuantityEdit, RangeSlider
from orbital.topology.connection import PortRef

LO_FREQUENCY_PARAM = "frequency_hz"
_SEVERITY_STYLE = {
    Severity.ERROR: (COLORS.red, "error"),
    Severity.WARNING: (COLORS.amber, "warning"),
    Severity.INFO: (COLORS.blue_soft, "info"),
}

Row = tuple[str, str, str | None]


# =============================================================================
# Small building blocks
# =============================================================================


def _caption(text: str) -> QLabel:
    label = QLabel(text)
    label.setFont(caption_font(10))
    label.setStyleSheet(f"color: {COLORS.text_muted};")
    return label


class Section(QWidget):
    """Captioned block with a divider above it."""

    def __init__(self, title: str, parent: QWidget | None = None, *, trailing: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        divider = QFrame(self)
        divider.setProperty("role", "divider")
        outer.addWidget(divider)
        header = QHBoxLayout()
        header.setContentsMargins(0, 4, 0, 0)
        header.addWidget(_caption(title))
        header.addStretch(1)
        if trailing is not None:
            header.addWidget(trailing)
        outer.addLayout(header)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(4)
        outer.addLayout(self.body)


class KeyValueList(QWidget):
    """Two-column list of read-only values; rows are reused across updates."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(5)
        self._grid.setColumnStretch(0, 1)
        self._labels: list[tuple[QLabel, QLabel]] = []

    def set_rows(self, rows: list[Row]) -> None:
        while len(self._labels) < len(rows):
            key = QLabel()
            key.setFont(ui_font(12))
            key.setStyleSheet(f"color: {COLORS.text_muted};")
            value = QLabel()
            value.setFont(mono_font(12))
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            index = len(self._labels)
            self._grid.addWidget(key, index, 0)
            self._grid.addWidget(value, index, 1)
            self._labels.append((key, value))
        for index, (key, value) in enumerate(self._labels):
            visible = index < len(rows)
            key.setVisible(visible)
            value.setVisible(visible)
            if visible:
                text_key, text_value, color = rows[index]
                key.setText(text_key)
                value.setText(text_value)
                value.setStyleSheet(f"color: {color or COLORS.text};")


class IssueList(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._shown: tuple[tuple[str, str], ...] = ()

    def set_issues(self, issues: list[Issue]) -> None:
        key = tuple((issue.code, issue.message) for issue in issues)
        if key == self._shown:
            return
        self._shown = key
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for issue in issues:
            self._layout.addWidget(self._card(issue))
        self.setVisible(bool(issues))

    @staticmethod
    def _card(issue: Issue) -> QFrame:
        color, icon_name = _SEVERITY_STYLE[issue.severity]
        card = QFrame()
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setStyleSheet(
            f"QFrame {{ background: {rgba(color, 0.07)}; border: 1px solid {rgba(color, 0.32)}; border-radius: 6px; }}"
            "QLabel { border: none; background: transparent; }"
        )
        layout = QHBoxLayout(card)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(icons.pixmap(icon_name, color, 15))
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        text = issue.message + (f"<br><span style='color:{COLORS.text_muted}'>{issue.hint}</span>" if issue.hint else "")
        label = QLabel(text)
        label.setWordWrap(True)
        label.setFont(ui_font(12))
        label.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label, 1)
        return card


class _CommitTextEdit(QPlainTextEdit):
    committed = Signal(str)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self.committed.emit(self.toPlainText())


def _button(text: str, icon_name: str, *, variant: str | None = None, color: str | None = None) -> QPushButton:
    button = QPushButton(icons.icon(icon_name, color or COLORS.text_secondary, 16), text)
    button.setIconSize(QSize(15, 15))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if variant:
        button.setProperty("variant", variant)
    return button


def _chip(definition: ComponentDefinition, size: int = 38) -> QLabel:
    accent = category_color(definition.category)
    chip = QLabel()
    chip.setFixedSize(size, size)
    chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    chip.setPixmap(symbol_pixmap(definition.symbol, accent, size - 14, stroke=1.4))
    chip.setStyleSheet(
        f"background: {rgba(accent.name(), 0.10)}; border: 1px solid {rgba(accent.name(), 0.35)}; border-radius: 8px;"
    )
    return chip


def _locate(result: SimulationResult | None, node_id: str) -> tuple[ChainResult | None, StageResult | None]:
    if result is None:
        return None, None
    found = result.chain_of(node_id)
    if found is None:
        return None, None
    chain = found[1]
    return chain, chain.stage_for(node_id)


# =============================================================================
# Pages
# =============================================================================


class _Page(QWidget):
    def update_live(self, result: SimulationResult | None) -> None:  # pragma: no cover - interface
        pass

    def refresh(self) -> None:  # pragma: no cover - interface
        pass


class DocumentPage(_Page):
    """Shown when nothing is selected: receiver properties and chain summary."""

    def __init__(self, document: DocumentController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document = document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(_caption("Receiver"))
        self._name = QLineEdit()
        self._name.setProperty("role", "heading")
        self._name.setPlaceholderText("Receiver name")
        self._name.editingFinished.connect(self._commit)
        layout.addWidget(self._name)
        self._description = _CommitTextEdit()
        self._description.setPlaceholderText("Description")
        self._description.setFixedHeight(88)
        self._description.committed.connect(lambda _text: self._commit())
        layout.addWidget(self._description)

        chain = Section("Signal Chain")
        self._architecture = QLabel()
        self._architecture.setWordWrap(True)
        self._architecture.setFont(ui_font(13, QFont.Weight.DemiBold))
        self._plan = QLabel()
        self._plan.setFont(mono_font(12))
        self._plan.setWordWrap(True)
        self._plan.setTextFormat(Qt.TextFormat.RichText)
        chain.body.addWidget(self._architecture)
        chain.body.addWidget(self._plan)
        layout.addWidget(chain)

        stats = Section("Document")
        self._stats = KeyValueList()
        stats.body.addWidget(self._stats)
        layout.addWidget(stats)

        tips = Section("Working With The Canvas")
        tip_text = QLabel(
            "• Drag components from the library onto the canvas<br>"
            "• Drag from an output port to an input port to connect<br>"
            "• Drop a component onto a wire to insert it (auto-tuned)<br>"
            "• Drag a connected input away to reroute or disconnect<br>"
            "• Right-click for actions · <b>Del</b> deletes · <b>F</b> fits"
        )
        tip_text.setWordWrap(True)
        tip_text.setFont(ui_font(12))
        tip_text.setStyleSheet(f"color: {COLORS.text_secondary}; line-height: 140%;")
        tips.body.addWidget(tip_text)
        layout.addWidget(tips)
        layout.addStretch(1)
        self.refresh()

    def _commit(self) -> None:
        self._document.set_document_info(self._name.text(), self._description.toPlainText())

    def refresh(self) -> None:
        graph = self._document.graph
        if not self._name.hasFocus():
            self._name.setText(graph.name)
        if not self._description.hasFocus() and self._description.toPlainText() != graph.description:
            self._description.setPlainText(graph.description)
        self._stats.set_rows([
            ("Components", str(len(graph)), None),
            ("Connections", str(len(graph.connections)), None),
            ("File", self._document.path.name if self._document.path else "Not saved", COLORS.text_secondary),
        ])

    def update_live(self, result: SimulationResult | None) -> None:
        self.refresh()
        chain = result.primary if result else None
        if chain is None:
            self._architecture.setText("No analysable chain")
            self._plan.setText(f"<span style='color:{COLORS.text_muted}'>Place an antenna and connect stages.</span>")
            return
        self._architecture.setText(chain.architecture)
        stops = " <span style='color:#465062'>→</span> ".join(
            f"<span style='color:{SIGNAL_COLOR if i == 0 else COLORS.violet_soft}'>{format_frequency(f)}</span>"
            for i, f in enumerate(chain.frequency_plan)
        )
        self._plan.setText(stops)
        rows = self._stats
        graph = self._document.graph
        rows.set_rows([
            ("Components", str(len(graph)), None),
            ("Connections", str(len(graph.connections)), None),
            ("Signal chains", str(len(result.chains)), None),
            ("Errors / warnings", f"{result.error_count} / {result.warning_count}",
             COLORS.red if result.error_count else (COLORS.amber if result.warning_count else COLORS.emerald)),
            ("File", self._document.path.name if self._document.path else "Not saved", COLORS.text_secondary),
        ])


class MixerPlan(QWidget):
    """Editable frequency plan of a mixer. LO and IF edits retune the driving oscillator."""

    def __init__(self, document: DocumentController, node_id: str, select_node: Callable[[str], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document = document
        self._node_id = node_id
        self._select_node = select_node
        self._stage: StageResult | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._rf = QLabel("—")
        self._rf.setFont(mono_font(12))
        self._rf.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._rf.setFixedWidth(132)
        self._lo = QuantityEdit(self._parse_frequency, lambda v: format_frequency(v, 4), self._step)
        self._if = QuantityEdit(self._parse_frequency, lambda v: format_frequency(v, 4), self._step)
        self._rows = {
            "rf": EditorRow("RF (input carrier)", self._rf),
            "lo": EditorRow("LO frequency", self._lo,
                            description="Edits the frequency of the oscillator driving this mixer."),
            "if": EditorRow("IF (output)", self._if,
                            description="Set the desired IF; the LO is retuned keeping the injection side."),
        }
        for row in self._rows.values():
            layout.addWidget(row)
        self._details = KeyValueList()
        layout.addWidget(self._details)
        self._source_link = QPushButton()
        self._source_link.setProperty("variant", "ghost")
        self._source_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._source_link.clicked.connect(self._open_source)
        layout.addWidget(self._source_link, 0, Qt.AlignmentFlag.AlignLeft)
        self._lo.committed.connect(self._set_lo)
        self._lo.rejected.connect(self._rows["lo"].show_error)
        self._if.committed.connect(self._set_if)
        self._if.rejected.connect(self._rows["if"].show_error)

    def _lo_source(self) -> str | None:
        graph = self._document.graph
        if not graph.has_node(self._node_id):
            return None
        driver = graph.driver_of(PortRef(self._node_id, "lo"))
        return driver.source.node_id if driver is not None else None

    def _parse_frequency(self, text: str) -> float:
        value = parse_frequency(text, self._display_unit())
        if value <= 0:
            raise ParameterError("Frequency must be positive")
        return value

    def _display_unit(self) -> DisplayUnit:
        reference = self._stage.lo_frequency_hz if self._stage and self._stage.lo_frequency_hz else 1e9
        return auto_frequency_unit(reference)

    @staticmethod
    def _step(value: float, direction: int) -> float:
        magnitude = 10 ** math.floor(math.log10(max(value, 1.0)))
        return max(value + direction * magnitude / 1000.0, 1.0)

    def _open_source(self) -> None:
        source = self._lo_source()
        if source:
            self._select_node(source)

    def _set_lo(self, frequency: float) -> None:
        source = self._lo_source()
        if source is None:
            return
        try:
            self._document.set_parameter(source, LO_FREQUENCY_PARAM, frequency)
            self._rows["lo"].clear_error()
        except ParameterError as error:
            self._rows["lo"].show_error(str(error))

    def _set_if(self, frequency: float) -> None:
        stage = self._stage
        source = self._lo_source()
        if stage is None or source is None or stage.lo_frequency_hz is None:
            return
        f_rf = stage.input_frequency_hz
        mode = self._document.graph.node(self._node_id).params.mode  # type: ignore[attr-defined]
        if mode is ConversionMode.SUM:
            lo = frequency - f_rf
        elif stage.lo_frequency_hz > f_rf:
            lo = f_rf + frequency
        else:
            lo = f_rf - frequency
        if lo <= 0:
            self._rows["if"].show_error("This IF is not reachable with the current injection side")
            return
        try:
            self._document.set_parameter(source, LO_FREQUENCY_PARAM, lo)
            self._rows["if"].clear_error()
        except ParameterError as error:
            self._rows["if"].show_error(str(error))

    def update_live(self, stage: StageResult | None) -> None:
        self._stage = stage
        source = self._lo_source()
        connected = source is not None
        self._lo.setReadOnly(not connected)
        self._if.setReadOnly(not connected or stage is None)
        if stage is None:
            self._rf.setText("—")
            self._if.setText("—")
            lo_value = None
            if connected:
                lo_value = getattr(self._document.graph.node(source).params, LO_FREQUENCY_PARAM, None)
            if lo_value is not None:
                self._lo.set_value(lo_value)
            else:
                self._lo.setText("—")
            self._details.set_rows([("Status", "not in an analysed chain" if connected else "no LO connected",
                                     COLORS.amber)])
        else:
            self._rf.setText(format_frequency(stage.input_frequency_hz, 4))
            if stage.lo_frequency_hz is not None:
                self._lo.set_value(stage.lo_frequency_hz)
            self._if.set_value(stage.output_frequency_hz)
            injection = "high-side" if (stage.lo_frequency_hz or 0) > stage.input_frequency_hz else "low-side"
            rows: list[Row] = [("Injection", injection, None)]
            if stage.image_frequency_hz is not None:
                rows.append(("Image frequency", format_frequency(stage.image_frequency_hz, 4), COLORS.text_secondary))
            if stage.image_rejection_db is not None:
                rejection = stage.image_rejection_db
                color = COLORS.emerald if rejection >= 20 else COLORS.amber
                rows.append(("Image rejection (pre-mixer)", format_db(rejection, 1), color))
            self._details.set_rows(rows)
        if connected:
            label = self._document.node_label(source)
            self._source_link.setText(f"Driven by {label}  →")
            self._source_link.setVisible(True)
        else:
            self._source_link.setVisible(False)


class NodePage(_Page):
    """Header, issues, live analysis, generated parameter editors and actions."""

    def __init__(self, inspector: Inspector, node_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._inspector = inspector
        self._document = inspector.document
        self._node_id = node_id
        node = self._document.graph.node(node_id)
        self._definition = self._document.registry.get(node.type_id)
        self._edits: dict[str, Callable[[], None]] = {}
        self._rows: dict[str, EditorRow] = {}
        definition = self._definition

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(_chip(definition), 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self._label = QLineEdit(node.label)
        self._label.setProperty("role", "heading")
        self._label.setToolTip("Component label (F2 on the canvas)")
        self._label.editingFinished.connect(self._rename)
        meta = QLabel(f"{definition.display_name} · {definition.category.value}")
        meta.setFont(ui_font(11))
        meta.setStyleSheet(f"color: {COLORS.text_muted}; padding-left: 5px;")
        titles.addWidget(self._label)
        titles.addWidget(meta)
        header.addLayout(titles, 1)
        layout.addLayout(header)
        description = QLabel(definition.description)
        description.setWordWrap(True)
        description.setFont(ui_font(12))
        description.setStyleSheet(f"color: {COLORS.text_secondary};")
        layout.addWidget(description)

        self._issues = IssueList()
        self._issues.hide()
        layout.addWidget(self._issues)

        live = Section("Live Analysis")
        self._live = KeyValueList()
        live.body.addWidget(self._live)
        layout.addWidget(live)

        self._plan: MixerPlan | None = None
        if definition.lo_input is not None:
            plan_section = Section("Frequency Plan")
            self._plan = MixerPlan(self._document, node_id, inspector.select_node_requested.emit)
            plan_section.body.addWidget(self._plan)
            layout.addWidget(plan_section)

        groups: OrderedDict[str, list[ParamField]] = OrderedDict()
        for field in node.params.fields():
            groups.setdefault(field.group, []).append(field)
        for group, fields in groups.items():
            section = Section(group)
            for field in fields:
                for row in self._make_rows(field):
                    section.body.addWidget(row)
            layout.addWidget(section)

        layout.addWidget(self._actions())
        layout.addStretch(1)
        self.refresh()

    # ------------------------------------------------------------------ editors

    def _params(self):
        return self._document.graph.node(self._node_id).params

    def _apply(self, name: str, value: object, row: EditorRow) -> None:
        try:
            self._document.set_parameter(self._node_id, name, value)
            row.clear_error()
        except ParameterError as error:
            row.show_error(str(error))
            self.refresh()

    def _make_rows(self, field: ParamField) -> list[EditorRow]:
        if isinstance(field.spec, Choice):
            return [self._choice_row(field)]
        rows = [self._numeric_row(field)]
        if field.spec.linked is not None:
            rows.append(self._linked_row(field))
        return rows

    def _numeric_row(self, field: ParamField) -> EditorRow:
        spec: Param = field.spec  # type: ignore[assignment]
        name = field.name

        def step(value: float, direction: int) -> float:
            if spec.integer:
                delta = 1.0
            elif spec.auto_prefix:
                delta = spec.display_unit(value).factor * 10 ** (-min(spec.decimals, 3))
            else:
                delta = spec.unit.to_si(spec.step)
            return min(max(value + direction * delta, spec.minimum), spec.maximum)

        edit = QuantityEdit(lambda text: spec.parse(text, float(getattr(self._params(), name))), spec.format, step)
        slider = None if spec.integer else RangeSlider(spec.minimum, spec.maximum, log_scale=spec.log_scale)
        row = EditorRow(spec.label, edit, description=spec.description, slider=slider)
        edit.committed.connect(lambda value: self._apply(name, value, row))
        edit.rejected.connect(row.show_error)
        if slider is not None:
            slider.dragged.connect(lambda value: self._apply(name, self._quantise(spec, value), row))

        def refresh() -> None:
            value = float(getattr(self._params(), name))
            edit.set_value(value)
            if slider is not None:
                slider.set_value(value)

        self._edits[name] = refresh
        self._rows[name] = row
        return row

    @staticmethod
    def _quantise(spec: Param, value: float) -> float:
        if spec.auto_prefix or spec.log_scale:
            if value <= 0:
                return value
            digits = 3 - int(math.floor(math.log10(abs(value))))
            return round(value, digits)
        display = round(spec.unit.to_display(value), spec.decimals)
        return min(max(spec.unit.to_si(display), spec.minimum), spec.maximum)

    def _linked_row(self, field: ParamField) -> EditorRow:
        spec: Param = field.spec  # type: ignore[assignment]
        linked = spec.linked
        assert linked is not None
        name = field.name

        def parse(text: str) -> float:
            value = parse_in_unit(text, linked.unit)
            if value < 0:
                raise ParameterError(f"{linked.label} cannot be negative")
            return value

        def fmt(value: float) -> str:
            return f"{format_number(linked.unit.to_display(value), linked.decimals)} {linked.unit.symbol}"

        def step(value: float, direction: int) -> float:
            return max(value + direction * linked.unit.to_si(linked.step), 0.0)

        edit = QuantityEdit(parse, fmt, step)
        row = EditorRow(linked.label, edit, description=linked.description)
        edit.committed.connect(lambda value: self._apply(name, linked.from_view(value), row))
        edit.rejected.connect(row.show_error)

        def refresh() -> None:
            edit.set_value(linked.to_view(float(getattr(self._params(), name))))

        self._edits[f"{name}__linked"] = refresh
        return row

    def _choice_row(self, field: ParamField) -> EditorRow:
        spec: Choice = field.spec  # type: ignore[assignment]
        name = field.name
        combo = QComboBox()
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        labels = dict(spec.labels)
        members = list(field.enum_type) if field.enum_type is not None else []
        for member in members:
            combo.addItem(labels.get(member.value, str(member.value)))
        row = EditorRow(spec.label, combo, description=spec.description)
        combo.setFixedWidth(170)
        combo.currentIndexChanged.connect(
            lambda index: self._apply(name, members[index], row) if 0 <= index < len(members) else None
        )

        def refresh() -> None:
            value = getattr(self._params(), name)
            index = members.index(value) if value in members else -1
            if combo.currentIndex() != index:
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)

        self._edits[name] = refresh
        return row

    # ------------------------------------------------------------------ actions

    def _actions(self) -> QWidget:
        section = Section("Actions")
        grid = QGridLayout()
        grid.setSpacing(6)
        self._tune = _button("Tune to Carrier", "wave")
        self._tune.setToolTip("Re-centre this component on the carrier frequency at its input")
        self._tune.clicked.connect(self._tune_to_carrier)
        self._analyzer = _button("Show in Analyzer", "target")
        self._analyzer.setToolTip("Display the spectrum at this component's output")
        self._analyzer.clicked.connect(lambda: self._inspector.spectrum_point_requested.emit(self._node_id))
        duplicate = _button("Duplicate", "duplicate")
        duplicate.clicked.connect(lambda: self._inspector.duplicate_requested.emit([self._node_id]))
        delete = _button("Delete", "trash", variant="danger")
        delete.clicked.connect(lambda: self._document.remove_items([self._node_id], []))
        grid.addWidget(self._tune, 0, 0)
        grid.addWidget(self._analyzer, 0, 1)
        grid.addWidget(duplicate, 1, 0)
        grid.addWidget(delete, 1, 1)
        section.body.addLayout(grid)
        return section

    def _tune_to_carrier(self) -> None:
        _, stage = _locate(self._inspector.result, self._node_id)
        if stage is not None:
            self._document.tune_to_frequency(self._node_id, stage.input_frequency_hz)

    def _rename(self) -> None:
        self._document.rename_node(self._node_id, self._label.text())
        self._label.setText(self._document.node_label(self._node_id))

    # ------------------------------------------------------------------- update

    def refresh(self) -> None:
        if not self._document.graph.has_node(self._node_id):
            return
        if not self._label.hasFocus():
            self._label.setText(self._document.node_label(self._node_id))
        for refresh in self._edits.values():
            refresh()
        self.update_live(self._inspector.result)

    def update_live(self, result: SimulationResult | None) -> None:
        graph = self._document.graph
        if not graph.has_node(self._node_id):
            return
        self._issues.set_issues(result.issues_for_node(self._node_id) if result else [])
        chain, stage = _locate(result, self._node_id)
        role = self._definition.role
        rows: list[Row]
        if result is None:
            rows = [("Status", "waiting for the first result", COLORS.text_muted)]
        elif role is ComponentRole.SOURCE:
            rows = self._source_rows(chain)
        elif role is ComponentRole.STAGE:
            rows = self._stage_rows(chain, stage)
        elif role is ComponentRole.LO_SOURCE:
            rows = self._lo_rows(result)
        else:
            rows = self._probe_rows(result)
        self._live.set_rows(rows)
        if self._plan is not None:
            self._plan.update_live(stage)
        tunable = False
        if stage is not None:
            node = graph.node(self._node_id)
            tuned = self._definition.tune(node.params, stage.input_frequency_hz)
            tunable = tuned is not None and tuned != node.params
        self._tune.setEnabled(tunable)
        self._analyzer.setEnabled(chain is not None and role in (ComponentRole.SOURCE, ComponentRole.STAGE))

    def _source_rows(self, chain: ChainResult | None) -> list[Row]:
        if chain is None or chain.source.node_id != self._node_id:
            return [("Status", "not analysed", COLORS.amber)]
        source, kpis = chain.source, chain.kpis
        return [
            ("Carrier at terminals", format_dbm(source.signal_power_dbm, 2), SIGNAL_COLOR),
            ("Antenna noise  k·Ta·B", format_dbm(source.noise_power_dbm, 2), COLORS.violet_soft),
            ("Input SNR", format_db(source.snr_db, 2), COLORS.emerald),
            ("Share of T_sys", f"{format_percent(source.antenna_temperature_k / kpis.system_noise_temperature_k, 1)}",
             None),
            ("System G/T", f"{format_db(kpis.g_over_t_db_k, 2, 'dB/K')}", COLORS.cyan),
            ("C/N0", format_db(kpis.carrier_to_noise_density_db_hz, 1, "dB·Hz"), None),
        ]

    def _stage_rows(self, chain: ChainResult | None, stage: StageResult | None) -> list[Row]:
        if chain is None or stage is None:
            return [("Status", "not in an analysed chain", COLORS.amber)]
        if abs(stage.output_frequency_hz - stage.input_frequency_hz) > 1.0:
            frequency = f"{format_frequency(stage.input_frequency_hz)} → {format_frequency(stage.output_frequency_hz)}"
        else:
            frequency = format_frequency(stage.output_frequency_hz)
        rows: list[Row] = [
            ("Carrier frequency", frequency, None),
            ("Gain at carrier", format_db(stage.gain_db, 2), None),
            ("Noise figure / Te", f"{format_db(stage.noise_figure_db, 2)} · {format_temperature(stage.noise_temperature_k)}",
             None),
            ("Noise contribution",
             f"{format_temperature(stage.contribution_k, 2)} · {format_percent(stage.contribution_fraction, 1)}",
             COLORS.violet_soft),
            ("Cumulative NF", format_db(stage.cumulative_noise_figure_db, 3), None),
            ("Output signal", format_dbm(stage.signal_power_dbm, 2), SIGNAL_COLOR),
            ("Output noise in B", format_dbm(stage.noise_power_dbm, 2), COLORS.violet_soft),
            ("SNR at output", format_db(stage.snr_db, 2), COLORS.emerald),
        ]
        if stage.output_p1db_dbm is not None:
            headroom = stage.output_p1db_dbm - stage.signal_power_dbm
            rows.append(("Headroom to P1dB", format_db(headroom, 1), COLORS.emerald if headroom > 10 else COLORS.amber))
        return rows

    def _lo_rows(self, result: SimulationResult) -> list[Row]:
        driven: list[StageResult] = []
        for chain in result.chains:
            driven.extend(s for s in chain.stages if s.lo_source_id == self._node_id)
        if not driven:
            return [("Status", "not driving an analysed mixer", COLORS.amber)]
        rows: list[Row] = []
        for stage in driven:
            rows.append((f"Drives {stage.label}", format_frequency(stage.lo_frequency_hz, 4), COLORS.fuchsia))
            rows.append(("Resulting IF", format_frequency(stage.output_frequency_hz, 4), None))
        return rows

    def _probe_rows(self, result: SimulationResult) -> list[Row]:
        reading = result.probe(self._node_id)
        if reading is None:
            return [("Status", "connect the input to a chain output", COLORS.amber)]
        return [
            ("Measuring", self._document.node_label(reading.tapped_node_id), None),
            ("Frequency", format_frequency(reading.frequency_hz, 4), None),
            ("Carrier power", format_dbm(reading.signal_power_dbm, 2), SIGNAL_COLOR),
            ("Noise power in B", format_dbm(reading.noise_power_dbm, 2), NOISE_COLOR),
            ("Total power", format_dbm(reading.total_power_dbm, 2), None),
            ("SNR", format_db(reading.snr_db, 2), COLORS.emerald),
        ]


class ConnectionPage(_Page):
    def __init__(self, inspector: Inspector, connection_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._inspector = inspector
        self._document = inspector.document
        self._connection_id = connection_id
        graph = self._document.graph
        connection = graph.connection(connection_id)
        self._connection = connection
        source_spec = graph.port_spec(connection.source)
        target_spec = graph.port_spec(connection.target)
        kind = "LO drive" if source_spec.kind is PortKind.LO else ("Measurement tap" if target_spec.tap else "Signal")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(_caption("Connection"))
        title = QLabel(f"{self._document.node_label(connection.source.node_id)} "
                       f"<span style='color:{COLORS.text_muted}'>{source_spec.label}</span>  →  "
                       f"{self._document.node_label(connection.target.node_id)} "
                       f"<span style='color:{COLORS.text_muted}'>{target_spec.label}</span>")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setFont(ui_font(15, QFont.Weight.DemiBold))
        title.setWordWrap(True)
        layout.addWidget(title)
        kind_label = QLabel(kind)
        kind_label.setStyleSheet(f"color: {COLORS.text_secondary};")
        layout.addWidget(kind_label)
        live = Section("Carried Signal")
        self._live = KeyValueList()
        live.body.addWidget(self._live)
        layout.addWidget(live)
        actions = Section("Actions")
        delete = _button("Delete Connection", "trash", variant="danger")
        delete.clicked.connect(lambda: self._document.remove_items([], [connection_id]))
        actions.body.addWidget(delete)
        layout.addWidget(actions)
        layout.addStretch(1)
        self.update_live(inspector.result)

    def update_live(self, result: SimulationResult | None) -> None:
        graph = self._document.graph
        if result is None or not graph.has_connection(self._connection_id):
            self._live.set_rows([("Status", "—", COLORS.text_muted)])
            return
        source_id = self._connection.source.node_id
        if graph.port_spec(self._connection.source).kind is PortKind.LO:
            params = graph.node(source_id).params
            self._live.set_rows([
                ("LO frequency", format_frequency(getattr(params, "frequency_hz", math.nan), 4), COLORS.fuchsia),
                ("LO power", format_dbm(getattr(params, "output_power_dbm", math.nan), 1), None),
            ])
            return
        found = result.chain_of(source_id)
        if found is None:
            self._live.set_rows([("Status", "not part of an analysed chain", COLORS.amber)])
            return
        chain = found[1]
        point = chain.point_index(source_id)
        assert point is not None
        self._live.set_rows([
            ("Frequency", format_frequency(chain.frequency_at(point), 4), None),
            ("Signal", format_dbm(chain.signal_dbm_at(point), 2), SIGNAL_COLOR),
            ("Noise in B", format_dbm(chain.noise_dbm_at(point), 2), COLORS.violet_soft),
            ("SNR", format_db(chain.snr_db_at(point), 2), COLORS.emerald),
        ])


class MultiPage(_Page):
    def __init__(self, inspector: Inspector, node_ids: list[str], connection_ids: list[str],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        document = inspector.document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(_caption("Selection"))
        parts = []
        if node_ids:
            parts.append(f"{len(node_ids)} component{'s' if len(node_ids) != 1 else ''}")
        if connection_ids:
            parts.append(f"{len(connection_ids)} connection{'s' if len(connection_ids) != 1 else ''}")
        title = QLabel(" · ".join(parts))
        title.setFont(ui_font(15, QFont.Weight.DemiBold))
        layout.addWidget(title)
        if node_ids:
            labels = QLabel(", ".join(document.node_label(n) for n in node_ids))
            labels.setWordWrap(True)
            labels.setStyleSheet(f"color: {COLORS.text_secondary};")
            layout.addWidget(labels)
        actions = Section("Actions")
        row = QHBoxLayout()
        duplicate = _button("Duplicate", "duplicate")
        duplicate.setEnabled(bool(node_ids))
        duplicate.clicked.connect(lambda: inspector.duplicate_requested.emit(list(node_ids)))
        delete = _button("Delete", "trash", variant="danger")
        delete.clicked.connect(lambda: document.remove_items(list(node_ids), list(connection_ids)))
        row.addWidget(duplicate)
        row.addWidget(delete)
        actions.body.addLayout(row)
        layout.addWidget(actions)
        layout.addStretch(1)


# =============================================================================
# Inspector
# =============================================================================


class Inspector(QFrame):
    spectrum_point_requested = Signal(str)
    select_node_requested = Signal(str)
    duplicate_requested = Signal(list)

    def __init__(self, document: DocumentController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.document = document
        self.result: SimulationResult | None = None
        self._node_ids: list[str] = []
        self._connection_ids: list[str] = []
        self._page: _Page | None = None
        self.setProperty("role", "panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(self._scroll)

        document.node_changed.connect(self._on_node_changed)
        document.node_removed.connect(self._on_removed)
        document.connection_removed.connect(self._on_removed)
        document.connection_added.connect(lambda _cid: self._refresh_page())
        document.metadata_changed.connect(self._on_metadata_changed)
        document.document_reset.connect(lambda: self.show_selection([], []))
        self.show_selection([], [])

    # ------------------------------------------------------------------ public

    def show_selection(self, node_ids: list[str], connection_ids: list[str]) -> None:
        graph = self.document.graph
        node_ids = [n for n in node_ids if graph.has_node(n)]
        connection_ids = [c for c in connection_ids if graph.has_connection(c)]
        if (node_ids, connection_ids) == (self._node_ids, self._connection_ids) and self._page is not None:
            return
        self._node_ids, self._connection_ids = node_ids, connection_ids
        self._rebuild()

    def set_result(self, result: SimulationResult) -> None:
        self.result = result
        if self._page is not None:
            self._page.update_live(result)

    def focus_label(self) -> None:
        if isinstance(self._page, NodePage):
            self._page._label.setFocus()  # noqa: SLF001
            self._page._label.selectAll()  # noqa: SLF001

    # ----------------------------------------------------------------- private

    def _rebuild(self) -> None:
        node_ids, connection_ids = self._node_ids, self._connection_ids
        if len(node_ids) == 1 and not connection_ids:
            page: _Page = NodePage(self, node_ids[0])
        elif len(connection_ids) == 1 and not node_ids:
            page = ConnectionPage(self, connection_ids[0])
        elif node_ids or connection_ids:
            page = MultiPage(self, node_ids, connection_ids)
        else:
            page = DocumentPage(self.document)
            page.update_live(self.result)
        old = self._scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self._page = page
        self._scroll.setWidget(page)

    def _refresh_page(self) -> None:
        if self._page is not None:
            self._page.refresh()
            self._page.update_live(self.result)

    def _on_node_changed(self, node_id: str) -> None:
        if isinstance(self._page, NodePage) and node_id in self._node_ids:
            self._page.refresh()
        elif isinstance(self._page, NodePage):
            self._page.update_live(self.result)  # e.g. a retuned LO changes this mixer's plan

    def _on_removed(self, item_id: str) -> None:
        if item_id in self._node_ids or item_id in self._connection_ids:
            self.show_selection(
                [n for n in self._node_ids if n != item_id], [c for c in self._connection_ids if c != item_id]
            )
        else:
            self._refresh_page()

    def _on_metadata_changed(self) -> None:
        if isinstance(self._page, DocumentPage):
            self._page.refresh()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(340, 600)
