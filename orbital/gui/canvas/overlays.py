"""Floating widgets layered over the canvas: chain header, legend, zoom bar, toast, empty state."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from orbital.core.formatting import format_frequency
from orbital.core.issues import Severity
from orbital.gui.canvas.analysis import CanvasAnalysis
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import caption_font, mono_font, ui_font
from orbital.gui.theme.tokens import COLORS, LO_COLOR, NOISE_COLOR, SIGNAL_COLOR
from orbital.gui.widgets.logo import LogoMark


def _overlay_frame(widget: QFrame, transparent: bool = False) -> None:
    widget.setProperty("role", "overlay")
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    if transparent:
        widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class ChainHeader(QFrame):
    """Top-left summary: receiver architecture and frequency plan of the primary chain."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _overlay_frame(self, transparent=True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 14, 9)
        layout.setSpacing(3)
        self._caption = QLabel("SIGNAL CHAIN")
        self._caption.setFont(caption_font(9))
        self._caption.setStyleSheet(f"color: {COLORS.text_muted};")
        self._architecture = QLabel()
        self._architecture.setFont(ui_font(13, QFont.Weight.DemiBold))
        self._plan = QLabel()
        self._plan.setFont(mono_font(11))
        self._plan.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self._caption)
        layout.addWidget(self._architecture)
        layout.addWidget(self._plan)
        self.set_analysis(None)

    def set_analysis(self, analysis: CanvasAnalysis | None) -> None:
        if analysis is None or not analysis.frequency_plan:
            self._architecture.setText("No analysable chain")
            self._plan.setText(f"<span style='color:{COLORS.text_muted}'>Connect an antenna to start</span>")
        else:
            self._architecture.setText(analysis.architecture)
            arrow = f"<span style='color:{COLORS.text_disabled}'>&nbsp;→&nbsp;</span>"
            stops = []
            for index, frequency in enumerate(analysis.frequency_plan):
                color = SIGNAL_COLOR if index == 0 else (COLORS.violet_soft if index < len(analysis.frequency_plan) - 1
                                                         else COLORS.emerald)
                stops.append(f"<span style='color:{color}'>{format_frequency(frequency, 3)}</span>")
            self._plan.setText(arrow.join(stops))
        self.adjustSize()


class _Swatch(QWidget):
    def __init__(self, color: str, style: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._style = style
        self.setFixedSize(QSize(18, 10))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        if self._style == "bar":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color)
            painter.drawRoundedRect(1, int(y) - 2, 16, 4, 2, 2)
            return
        pen = QPen(self._color, 2.0)
        if self._style == "dash":
            pen.setDashPattern([2.0, 2.0])
        painter.setPen(pen)
        painter.drawLine(QPointF(1, y), QPointF(17, y))
        if self._style == "flow":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#E6FBFF"))
            painter.drawEllipse(QPointF(9, y), 2.0, 2.0)


class Legend(QFrame):
    ENTRIES = (
        (SIGNAL_COLOR, "flow", "Signal path"),
        (LO_COLOR, "flow", "LO drive"),
        (COLORS.emerald, "dash", "Probe tap"),
        (COLORS.amber, "line", "Warning"),
        (COLORS.red, "dash", "Error"),
        (NOISE_COLOR, "bar", "Noise share"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _overlay_frame(self, transparent=True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 12, 6)
        layout.setSpacing(12)
        for color, style, text in self.ENTRIES:
            item = QHBoxLayout()
            item.setSpacing(6)
            item.addWidget(_Swatch(color, style))
            label = QLabel(text)
            label.setFont(ui_font(11))
            label.setStyleSheet(f"color: {COLORS.text_secondary};")
            item.addWidget(label)
            layout.addLayout(item)
        self.adjustSize()


class ZoomBar(QFrame):
    zoom_in = Signal()
    zoom_out = Signal()
    zoom_reset = Signal()
    fit = Signal()
    arrange = Signal()
    grid_toggled = Signal(bool)
    snap_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _overlay_frame(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        def button(name: str, tip: str, checkable: bool = False) -> QToolButton:
            widget = QToolButton(self)
            widget.setIcon(icons.icon(name, size=16))
            widget.setIconSize(QSize(16, 16))
            widget.setToolTip(tip)
            widget.setCheckable(checkable)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(widget)
            return widget

        self._grid = button("grid", "Show grid", checkable=True)
        self._snap = button("magnet", "Snap to grid", checkable=True)
        self._arrange = button("arrange", "Auto-arrange components")
        separator = QFrame(self)
        separator.setProperty("role", "vdivider")
        separator.setFixedHeight(18)
        layout.addWidget(separator)
        self._out = button("minus", "Zoom out  (−)")
        self._level = QToolButton(self)
        self._level.setProperty("role", "text")
        self._level.setToolTip("Reset zoom to 100 %  (Ctrl+0)")
        self._level.setFixedWidth(52)
        self._level.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self._level)
        self._in = button("plus", "Zoom in  (+)")
        self._fit = button("fit", "Fit to view  (F)")

        self._grid.toggled.connect(self.grid_toggled)
        self._snap.toggled.connect(self.snap_toggled)
        self._arrange.clicked.connect(self.arrange)
        self._out.clicked.connect(self.zoom_out)
        self._in.clicked.connect(self.zoom_in)
        self._level.clicked.connect(self.zoom_reset)
        self._fit.clicked.connect(self.fit)
        self.set_zoom(1.0)

    def set_zoom(self, zoom: float) -> None:
        self._level.setText(f"{zoom * 100:.0f}%")

    def set_toggles(self, grid: bool, snap: bool) -> None:
        for widget, value in ((self._grid, grid), (self._snap, snap)):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)


class Toast(QFrame):
    """Transient message near the bottom of the canvas."""

    _COLORS = {
        Severity.INFO: (COLORS.blue_soft, "info"),
        Severity.WARNING: (COLORS.amber, "warning"),
        Severity.ERROR: (COLORS.red, "error"),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 14, 7)
        layout.setSpacing(8)
        self._icon = QLabel(self)
        self._text = QLabel(self)
        self._text.setFont(ui_font(12))
        layout.addWidget(self._icon)
        layout.addWidget(self._text)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._on_faded)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self.hide()

    def show_message(self, message: str, severity: int = int(Severity.INFO)) -> None:
        color, icon_name = self._COLORS.get(Severity(severity), self._COLORS[Severity.INFO])
        self._icon.setPixmap(icons.pixmap(icon_name, color, 16))
        self._text.setText(message)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 64)
        self.show()
        self.raise_()
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start(2600 if severity < Severity.WARNING else 3800)

    def _fade_out(self) -> None:
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_faded(self) -> None:
        if self._effect.opacity() <= 0.01:
            self.hide()


class EmptyState(QFrame):
    """Shown when the canvas has no components; every button works."""

    load_example = Signal()
    add_antenna = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "empty")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(8)
        layout.addWidget(LogoMark(34, self), 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("Design a receiver chain")
        title.setFont(ui_font(16, QFont.Weight.DemiBold))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text = QLabel("Drag components from the library onto the canvas and wire\n"
                      "them output → input, or start from a worked example.")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setStyleSheet(f"color: {COLORS.text_secondary};")
        layout.addSpacing(4)
        layout.addWidget(title)
        layout.addWidget(text)
        layout.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        example = QPushButton("Load Example")
        example.setProperty("variant", "primary")
        antenna = QPushButton("Place Antenna")
        for widget in (example, antenna):
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
        example.clicked.connect(self.load_example)
        antenna.clicked.connect(self.add_antenna)
        buttons.addStretch(1)
        buttons.addWidget(example)
        buttons.addWidget(antenna)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.adjustSize()
