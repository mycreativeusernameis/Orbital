"""Shared PyQtGraph styling and the card frame that hosts every chart."""

from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from orbital.gui.theme.fonts import mono_font, ui_font
from orbital.gui.theme.tokens import COLORS

PLOT_BACKGROUND = "#0C1219"
_configured = False


def configure_pyqtgraph() -> None:
    global _configured
    if not _configured:
        pg.setConfigOptions(antialias=True, background=PLOT_BACKGROUND, foreground=COLORS.text_muted)
        _configured = True


def pen(color: str, width: float = 1.5, *, alpha: float = 1.0, style: Qt.PenStyle = Qt.PenStyle.SolidLine) -> QPen:
    qcolor = QColor(color)
    qcolor.setAlphaF(alpha)
    result = QPen(qcolor, width)
    result.setCosmetic(True)
    result.setStyle(style)
    return result


def brush(color: str, alpha: float) -> QColor:
    qcolor = QColor(color)
    qcolor.setAlphaF(alpha)
    return qcolor


def make_plot(*, left: str = "", bottom: str = "", left_units: str | None = None,
              bottom_units: str | None = None) -> pg.PlotWidget:
    """A themed plot widget: subtle grid, muted axes, no mouse-wheel zoom surprises."""
    configure_pyqtgraph()
    widget = pg.PlotWidget()
    widget.setBackground(PLOT_BACKGROUND)
    widget.setFrameShape(QFrame.Shape.NoFrame)
    widget.setMinimumHeight(140)
    item = widget.getPlotItem()
    item.setMenuEnabled(False)
    item.hideButtons()
    item.showGrid(x=True, y=True, alpha=0.10)
    item.getViewBox().setMouseEnabled(x=False, y=False)
    item.getViewBox().setDefaultPadding(0.02)
    tick_font = ui_font(10)
    for name in ("left", "bottom"):
        axis = item.getAxis(name)
        axis.setPen(pen(COLORS.border_strong, 1.0))
        axis.setTextPen(pen(COLORS.text_muted, 1.0))
        axis.setTickFont(tick_font)
        axis.setStyle(tickLength=-4, tickTextOffset=6)
    item.getAxis("bottom").setTickFont(ui_font(9))
    item.getAxis("bottom").setStyle(hideOverlappingLabels=False)
    label_style = {"color": COLORS.text_muted, "font-size": "10px"}
    if left:
        item.setLabel("left", left, units=left_units, **label_style)
    if bottom:
        item.setLabel("bottom", bottom, units=bottom_units, **label_style)
    item.getAxis("left").setWidth(48)
    return widget


def set_plot_empty(plot: pg.PlotWidget, empty: bool) -> None:
    """Hide tick values and grid while a chart has no data (no meaningless 0…1 axes)."""
    item = plot.getPlotItem()
    for name in ("left", "bottom"):
        item.getAxis(name).setStyle(showValues=not empty)
    item.showGrid(x=not empty, y=not empty, alpha=0.10)


class ChartCard(QFrame):
    """Card with a title, a rich-text subtitle, optional controls and a chart body."""

    def __init__(self, title: str, body: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chartCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#chartCard {{ background: {PLOT_BACKGROUND}; border: 1px solid {COLORS.border}; border-radius: 8px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 6)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title = QLabel(title)
        self.title.setFont(ui_font(12, QFont.Weight.DemiBold))
        self.subtitle = QLabel()
        self.subtitle.setFont(mono_font(10))
        self.subtitle.setTextFormat(Qt.TextFormat.RichText)
        self.subtitle.setStyleSheet(f"color: {COLORS.text_muted};")
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        header.addLayout(text, 1)
        self.controls = QHBoxLayout()
        self.controls.setSpacing(4)
        header.addLayout(self.controls)
        layout.addLayout(header)
        self._layout = layout
        layout.addWidget(body, 1)

    def add_toolbar(self) -> QHBoxLayout:
        """A row of controls between the header and the chart.

        The row never imposes a minimum width on the card: a card adapts its toolbar to
        the width it is given (see ``SpectrumAnalyzer._fit_toolbar``), so the two must
        not feed back into each other.
        """
        holder = QWidget()
        holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(holder)
        row.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(6)
        self._layout.insertWidget(1, holder)
        return row

    def set_subtitle(self, html: str) -> None:
        self.subtitle.setText(html)


def span(color: str, text: str) -> str:
    return f"<span style='color:{color}'>{text}</span>"


class CategoryTicks:
    """Category labels on a bottom axis, thinned out when they would overlap."""

    def __init__(self, plot: pg.PlotWidget) -> None:
        self._plot = plot
        self._labels: list[str] = []
        plot.getPlotItem().getViewBox().sigResized.connect(self._apply)

    def set_labels(self, labels: list[str]) -> None:
        self._labels = list(labels)
        self._apply()

    def clear(self) -> None:
        self._labels = []
        self._plot.getPlotItem().getAxis("bottom").setTicks(None)

    def _apply(self, *_args: object) -> None:
        if not self._labels:
            return
        axis = self._plot.getPlotItem().getAxis("bottom")
        view = self._plot.getPlotItem().getViewBox()
        x_range = view.viewRange()[0]
        span = max(x_range[1] - x_range[0], 1e-9)
        pixels_per_unit = view.width() / span if view.width() > 0 else 0.0
        metrics = QFontMetricsF(ui_font(9))
        widest = max(metrics.horizontalAdvance(label) for label in self._labels) + 8.0
        step = 1 if pixels_per_unit <= 0 else max(1, math.ceil(widest / pixels_per_unit))
        major = [(float(i), label) for i, label in enumerate(self._labels) if i % step == 0]
        minor = [(float(i), "") for i in range(len(self._labels)) if i % step]
        axis.setTicks([major, minor])
