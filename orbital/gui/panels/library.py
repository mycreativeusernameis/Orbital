"""Searchable, categorised component library. Entries drag onto the canvas."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from orbital.components.base import ComponentCategory, ComponentDefinition
from orbital.components.registry import ComponentRegistry
from orbital.gui.canvas.scene import COMPONENT_MIME
from orbital.gui.canvas.symbols import paint_symbol
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import caption_font, ui_font
from orbital.gui.theme.tokens import COLORS, category_color, qcolor


def drag_pixmap(definition: ComponentDefinition) -> QPixmap:
    """A compact card used as the drag cursor image."""
    ratio = 2.0
    width, height = 170, 44
    pixmap = QPixmap(int(width * ratio), int(height * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    accent = category_color(definition.category)
    painter.setPen(QPen(qcolor(accent.name(), 0.7), 1.2))
    painter.setBrush(qcolor(COLORS.surface_3, 0.95))
    painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 7, 7)
    chip = QRectF(8, 8, 28, 28)
    painter.setPen(QPen(qcolor(accent.name(), 0.3), 1))
    painter.setBrush(qcolor(accent.name(), 0.12))
    painter.drawRoundedRect(chip, 6, 6)
    paint_symbol(painter, definition.symbol, chip.adjusted(4, 4, -4, -4), accent, 1.4)
    painter.setPen(QColor(COLORS.text))
    painter.setFont(ui_font(13, QFont.Weight.Medium))
    painter.drawText(QRectF(44, 0, width - 50, height), Qt.AlignmentFlag.AlignVCenter, definition.display_name)
    painter.end()
    return pixmap


class LibraryItem(QWidget):
    """One component type: symbol chip, name and a one-line description."""

    activated = Signal(str)

    HEIGHT = 46

    def __init__(self, definition: ComponentDefinition, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.definition = definition
        self._hover = False
        self._press_pos: QPoint | None = None
        self._accent = category_color(definition.category)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(
            f"<b>{definition.display_name}</b><br>{definition.description}"
            f"<br><span style='color:{COLORS.text_muted}'>Drag onto the canvas, or double-click to add</span>"
        )
        self._search = definition.search_text()

    def matches(self, query: str) -> bool:
        return all(token in self._search for token in query.lower().split())

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(4, 1, -4, -1)
        if self._hover:
            painter.setPen(QPen(QColor(COLORS.border_strong), 1))
            painter.setBrush(QColor(COLORS.surface_3))
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        chip = QRectF(rect.left() + 8, rect.center().y() - 14, 28, 28)
        painter.setPen(QPen(qcolor(self._accent.name(), 0.28 if not self._hover else 0.5), 1))
        painter.setBrush(qcolor(self._accent.name(), 0.08 if not self._hover else 0.14))
        painter.drawRoundedRect(chip, 6, 6)
        paint_symbol(painter, self.definition.symbol, chip.adjusted(4.5, 4.5, -4.5, -4.5), self._accent, 1.3)
        text_left = chip.right() + 10
        text_width = rect.right() - text_left - 6
        painter.setFont(ui_font(13, QFont.Weight.Medium))
        painter.setPen(QColor(COLORS.text))
        painter.drawText(QRectF(text_left, rect.top() + 5, text_width, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.definition.display_name)
        font = ui_font(11)
        painter.setFont(font)
        painter.setPen(QColor(COLORS.text_muted))
        description = QFontMetricsF(font).elidedText(self.definition.description, Qt.TextElideMode.ElideRight,
                                                     text_width)
        painter.drawText(QRectF(text_left, rect.top() + 22, text_width, 16),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, description)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() < 6:
            return
        self._press_pos = None
        mime = QMimeData()
        mime.setData(COMPONENT_MIME, QByteArray(self.definition.type_id.encode("utf-8")))
        mime.setText(self.definition.display_name)
        drag = QDrag(self)
        drag.setMimeData(mime)
        pixmap = drag_pixmap(self.definition)
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(22, 22))
        self._press_pos = None  # the drag consumes the release event
        drag.exec(Qt.DropAction.CopyAction)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._press_pos = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.definition.type_id)


class _CategoryHeader(QWidget):
    toggled = Signal(bool)

    def __init__(self, category: ComponentCategory, count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._expanded = True
        self._category = category
        self._count = count
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_count(self, count: int) -> None:
        self._count = count
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        if expanded != self._expanded:
            self._expanded = expanded
            self.update()
            self.toggled.emit(expanded)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_expanded(not self._expanded)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        chevron = icons.pixmap("chevron-down" if self._expanded else "chevron-right", COLORS.text_muted, 12)
        painter.drawPixmap(10, (self.height() - 12) // 2, chevron)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(category_color(self._category))
        painter.drawEllipse(QRectF(28, self.height() / 2 - 3, 6, 6))
        font = caption_font(10)
        painter.setFont(font)
        painter.setPen(QColor(COLORS.text_secondary))
        room = self.width() - 40 - 34
        text = QFontMetricsF(font).elidedText(self._category.value.upper(), Qt.TextElideMode.ElideRight, room)
        painter.drawText(QRectF(40, 0, room, self.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         text)
        painter.setFont(ui_font(11))
        painter.setPen(QColor(COLORS.text_muted))
        painter.drawText(QRectF(self.width() - 34, 0, 22, self.height()),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(self._count))


class _CategorySection(QWidget):
    def __init__(self, category: ComponentCategory, definitions: list[ComponentDefinition],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(0)
        self.header = _CategoryHeader(category, len(definitions), self)
        layout.addWidget(self.header)
        self.items = [LibraryItem(definition, self) for definition in definitions]
        for item in self.items:
            layout.addWidget(item)
        self.header.toggled.connect(lambda _expanded: self.apply_filter(self._query))
        self._query = ""

    def apply_filter(self, query: str) -> int:
        self._query = query
        searching = bool(query.strip())
        visible = 0
        for item in self.items:
            match = item.matches(query) if searching else True
            visible += match
            item.setVisible(match and (self.header.expanded or searching))
        self.header.set_count(visible)
        self.setVisible(visible > 0)
        return visible


class ComponentLibrary(QFrame):
    """Left panel: search box and collapsible categories of draggable components."""

    component_activated = Signal(str)

    def __init__(self, registry: ComponentRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(self)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(12, 12, 12, 10)
        header_layout.setSpacing(10)
        title_row = QHBoxLayout()
        title = QLabel("Components")
        title.setFont(caption_font(10))
        title.setStyleSheet(f"color: {COLORS.text_muted};")
        self._total = QLabel(str(len(registry)))
        self._total.setFont(ui_font(11))
        self._total.setStyleSheet(f"color: {COLORS.text_muted};")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self._total)
        header_layout.addLayout(title_row)
        self.search = QLineEdit(header)
        self.search.setPlaceholderText("Search components")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", COLORS.text_muted, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._apply_filter)
        header_layout.addWidget(self.search)
        layout.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(4, 0, 4, 8)
        content_layout.setSpacing(2)
        self._sections: list[_CategorySection] = []
        for category, definitions in registry.by_category().items():
            if not definitions:
                continue
            section = _CategorySection(category, definitions, content)
            for item in section.items:
                item.activated.connect(self.component_activated)
            self._sections.append(section)
            content_layout.addWidget(section)
        self._no_results = QLabel("No components match")
        self._no_results.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._no_results.setStyleSheet(f"color: {COLORS.text_muted}; padding: 24px;")
        self._no_results.hide()
        content_layout.addWidget(self._no_results)
        content_layout.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        hint = QLabel("Drag onto the canvas · double-click to add")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setFont(ui_font(11))
        hint.setStyleSheet(f"color: {COLORS.text_muted}; padding: 9px 10px; border-top: 1px solid {COLORS.border};")
        layout.addWidget(hint)

    def _apply_filter(self, text: str) -> None:
        visible = sum(section.apply_filter(text) for section in self._sections)
        self._no_results.setVisible(visible == 0)
        self._total.setText(str(visible))

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(240, 600)
