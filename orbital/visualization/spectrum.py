"""Live spectrum analyser display.

The engine supplies the *expected* display (signal + noise per resolution bandwidth);
this widget adds realistic measurement fluctuations — each displayed bin of an
N-trace average of noise power is Gamma(N, 1/N) distributed — at ~20 frames/s.
"""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QFont, QFontMetrics, QResizeEvent
from PySide6.QtWidgets import QComboBox, QMenu, QSizePolicy, QToolButton, QWidget

from orbital.core.formatting import format_dbm, format_frequency, format_number
from orbital.engine.results import SimulationResult, SpectrumTrace
from orbital.engine.spectrum import SpectrumSettings, point_label
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import mono_font
from orbital.gui.theme.tokens import COLORS, NOISE_COLOR, SIGNAL_COLOR
from orbital.visualization.chart_style import (
    PLOT_BACKGROUND,
    ChartCard,
    brush,
    make_plot,
    pen,
    set_plot_empty,
    span,
)

SPANS: tuple[tuple[str, float | None], ...] = (
    ("Span auto", None), ("Span 1 MHz", 1e6), ("Span 5 MHz", 5e6), ("Span 10 MHz", 10e6),
    ("Span 20 MHz", 20e6), ("Span 50 MHz", 50e6), ("Span 100 MHz", 100e6), ("Span 200 MHz", 200e6),
    ("Span 500 MHz", 500e6), ("Span 1 GHz", 1e9),
)
RBWS: tuple[tuple[str, float | None], ...] = (
    ("RBW auto", None), ("RBW 1 kHz", 1e3), ("RBW 10 kHz", 10e3), ("RBW 30 kHz", 30e3),
    ("RBW 100 kHz", 100e3), ("RBW 300 kHz", 300e3), ("RBW 1 MHz", 1e6), ("RBW 3 MHz", 3e6),
)
AVERAGES = (1, 4, 16, 64)
PEAK_HEADROOM = 0.28
"""Fraction of the plot height kept free above the peak for its label."""
FRAME_MS = 50


POINT_COMBO_MIN_WIDTH = 104
POINT_COMBO_MAX_WIDTH = 210


COMBO_PADDING_LEFT = 7
COMBO_PADDING_RIGHT = 2
COMBO_ARROW_WIDTH = 16


def _combo(tip: str, *, flexible: bool = False) -> QComboBox:
    """Toolbar selector. Fixed ones fit their longest entry; the flexible one absorbs the squeeze."""
    combo = QComboBox()
    combo.setToolTip(tip)
    combo.setCursor(Qt.CursorShape.PointingHandCursor)
    font = QFont(combo.font())
    font.setPixelSize(11)
    combo.setFont(font)
    combo.setStyleSheet(
        f"QComboBox {{ padding: 2px {COMBO_PADDING_RIGHT}px 2px {COMBO_PADDING_LEFT}px; }}"
        f"QComboBox::drop-down {{ width: {COMBO_ARROW_WIDTH}px; }}"
    )
    if flexible:
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
        combo.setMinimumWidth(POINT_COMBO_MIN_WIDTH)
        combo.setMaximumWidth(POINT_COMBO_MAX_WIDTH)
        combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    else:
        combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return combo


def _fit_to_items(combo: QComboBox) -> None:
    """Fixed width that shows the longest entry whole (no wasted space in a tight toolbar)."""
    metrics = QFontMetrics(combo.font())
    text = max((metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
    chrome = COMBO_PADDING_LEFT + COMBO_PADDING_RIGHT + COMBO_ARROW_WIDTH + 2  # + 1 px border each side
    combo.setFixedWidth(text + chrome + 6)  # small slack for hinting differences


class SpectrumAnalyzer(ChartCard):
    settings_changed = Signal(object)  # SpectrumSettings

    def __init__(self, parent: QWidget | None = None) -> None:
        self._plot = make_plot(left="Power (dBm)", bottom="Frequency", bottom_units="Hz")
        super().__init__("Spectrum Analyzer", self._plot, parent)
        item = self._plot.getPlotItem()

        self._point = _combo("Measurement point (chain node or analyser probe)", flexible=True)
        self._span = _combo("Frequency span")
        for text, value in SPANS:
            self._span.addItem(text, value)
        self._rbw = _combo("Resolution bandwidth")
        for text, value in RBWS:
            self._rbw.addItem(text, value)
        self._average = _combo("Trace averaging (video averages); the default is set in Settings")
        for count in AVERAGES:
            self._average.addItem(f"Avg {count}", count)
        self._average.setCurrentIndex(1)
        for combo in (self._span, self._rbw, self._average):
            _fit_to_items(combo)
        self._hold = self._tool("activity", "Max hold", checkable=True)
        self._live = self._tool("pause", "Freeze display", checkable=True)
        self._options = self._tool("sliders", "Analyzer settings: span, resolution bandwidth, averaging")
        self._options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._options.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")
        self._options.setMenu(self._build_options_menu())
        toolbar = self.add_toolbar()
        for widget in (self._point, self._span, self._rbw, self._average):
            toolbar.addWidget(widget)
        toolbar.addStretch(1)
        self._toolbar = toolbar
        for widget in (self._options, self._hold, self._live):
            self.controls.addWidget(widget)

        self._channel = pg.LinearRegionItem(values=(0, 1), movable=False, brush=brush(SIGNAL_COLOR, 0.05),
                                            pen=pen(SIGNAL_COLOR, 1.0, alpha=0.22))
        self._channel.setZValue(-10)
        item.addItem(self._channel)
        self._floor = pg.InfiniteLine(angle=0, pen=pen(NOISE_COLOR, 1.0, alpha=0.85, style=Qt.PenStyle.DashLine),
                                      label="", labelOpts={"position": 0.02, "color": COLORS.violet_soft,
                                                           "anchors": [(0, -0.15), (0, -0.15)],
                                                           # a chip stays legible over a noisy trace
                                                           "fill": brush(PLOT_BACKGROUND, 0.9),
                                                           "border": pen(NOISE_COLOR, 1.0, alpha=0.45)})
        self._floor.setZValue(10)  # display line and its chip stay above the trace
        item.addItem(self._floor)
        self._max_hold = item.plot(pen=pen(COLORS.amber, 1.0, alpha=0.55))
        self._trace = item.plot(pen=pen(SIGNAL_COLOR, 1.25), fillLevel=-400.0, brush=brush(SIGNAL_COLOR, 0.07))
        self._peak = pg.ScatterPlotItem(size=9, symbol="t", brush=brush(COLORS.text, 0.95), pen=pen(COLORS.canvas, 1.0))
        item.addItem(self._peak)
        self._peak_label = pg.TextItem(color=COLORS.text, anchor=(0.5, 1.6))
        self._peak_label.setFont(mono_font(10))
        item.addItem(self._peak_label)
        self._empty = pg.TextItem("No signal chain to measure", color=COLORS.text_muted, anchor=(0.5, 0.5))
        item.addItem(self._empty)
        self._empty.hide()

        self._spectrum: SpectrumTrace | None = None
        self._linear: np.ndarray | None = None
        self._held: np.ndarray | None = None
        self._points_key: tuple = ()
        self._requested: str | None = None
        self._y_range: tuple[float, float] | None = None
        self._rng = np.random.default_rng()
        self._points_setting = 801
        self._live_noise = True
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._render_frame)

        self._point.currentIndexChanged.connect(self._on_point_selected)
        self._span.currentIndexChanged.connect(lambda _i: self._emit_settings())
        self._rbw.currentIndexChanged.connect(lambda _i: self._emit_settings())
        self._average.currentIndexChanged.connect(lambda _i: self._reset_hold())
        self._hold.toggled.connect(lambda _on: self._reset_hold())
        self._live.toggled.connect(self._on_freeze)

    def _build_options_menu(self) -> QMenu:
        """Every selector stays reachable here, also when a narrow card hides its combo."""
        menu = QMenu(self._options)
        for title, combo in (("Span", self._span), ("Resolution bandwidth", self._rbw),
                             ("Averaging", self._average)):
            submenu = menu.addMenu(title)
            submenu.aboutToShow.connect(lambda m=submenu, c=combo: self._fill_choice_menu(m, c))
        return menu

    def _fill_choice_menu(self, menu: QMenu, combo: QComboBox) -> None:
        menu.clear()
        group = QActionGroup(menu)
        for index in range(combo.count()):
            if combo is self._average:
                count = combo.itemData(index)
                text = "Off" if count == 1 else f"{count} traces"
            else:
                text = combo.itemText(index).split(maxsplit=1)[-1]  # "RBW 300 kHz" → "300 kHz"
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(index == combo.currentIndex())
            action.triggered.connect(lambda _checked=False, c=combo, i=index: c.setCurrentIndex(i))
            group.addAction(action)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_toolbar()

    def _fit_toolbar(self) -> None:
        """Show the selectors whole or not at all: drop averaging, then RBW, on narrow cards."""
        margins = self.contentsMargins()
        layout_margins = self.layout().contentsMargins()
        available = (self.width() - margins.left() - margins.right()
                     - layout_margins.left() - layout_margins.right())
        spacing = max(self._toolbar.spacing(), 0)
        used = POINT_COMBO_MIN_WIDTH
        fits = True
        for combo in (self._span, self._rbw, self._average):
            needed = (combo.minimumWidth() or combo.sizeHint().width()) + spacing
            fits = fits and used + needed <= available
            combo.setVisible(fits)
            if fits:
                used += needed

    @staticmethod
    def _tool(icon_name: str, tip: str, *, checkable: bool = False) -> QToolButton:
        button = QToolButton()
        button.setIcon(icons.icon(icon_name, size=15))
        button.setIconSize(QSize(15, 15))
        button.setToolTip(tip)
        button.setCheckable(checkable)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    # ----------------------------------------------------------------- settings

    def settings(self) -> SpectrumSettings:
        return SpectrumSettings(
            probe_node_id=self._requested,
            span_hz=self._span.currentData(),
            rbw_hz=self._rbw.currentData(),
            points=self._points_setting,
        )

    def configure(self, *, points: int, live_noise: bool, averaging: int) -> None:
        """Apply user preferences."""
        changed = points != self._points_setting
        self._points_setting = points
        self._live_noise = live_noise
        index = self._average.findData(averaging)
        if index < 0:
            self._average.addItem(f"Avg {averaging}", averaging)
            index = self._average.count() - 1
            _fit_to_items(self._average)
        self._average.setCurrentIndex(index)
        self._update_timer()
        if changed:
            self._emit_settings()

    def request_point(self, node_id: str | None) -> None:
        self._requested = node_id
        self._emit_settings()

    def _emit_settings(self) -> None:
        self._reset_hold()
        self.settings_changed.emit(self.settings())

    def _on_point_selected(self, index: int) -> None:
        if index < 0:
            return
        self._requested = self._point.itemData(index)
        self._emit_settings()

    def _on_freeze(self, frozen: bool) -> None:
        self._live.setIcon(icons.icon("play" if frozen else "pause", size=15))
        self._live.setToolTip("Resume display" if frozen else "Freeze display")
        self._update_timer()

    # ------------------------------------------------------------------ results

    def set_result(self, result: SimulationResult) -> None:
        self._update_points(result)
        spectrum = result.spectrum
        if spectrum is None:
            self._spectrum = None
            self._linear = None
            for curve in (self._trace, self._max_hold):
                curve.setData([], [])
            self._peak.setData([], [])
            self._peak_label.setText("")
            self._floor.hide()
            self._channel.hide()
            self._empty.show()
            self._empty.setPos(0.5, 0.5)
            self._plot.getPlotItem().setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
            set_plot_empty(self._plot, True)
            self.set_subtitle(span(COLORS.text_muted, "Connect an antenna to a receiver chain"))
            self._update_timer()
            return
        self._empty.hide()
        set_plot_empty(self._plot, False)
        previous = self._spectrum
        self._spectrum = spectrum
        self._linear = np.power(10.0, spectrum.total_dbm / 10.0)
        if previous is None or previous.center_hz != spectrum.center_hz or previous.span_hz != spectrum.span_hz \
                or previous.frequency_hz.size != spectrum.frequency_hz.size:
            self._reset_hold()
        half = spectrum.channel_bandwidth_hz / 2.0
        self._channel.setRegion((spectrum.carrier_frequency_hz - half, spectrum.carrier_frequency_hz + half))
        self._channel.show()
        self._floor.setValue(spectrum.noise_floor_dbm)
        self._floor.label.setFormat(f"floor {format_number(spectrum.noise_floor_dbm, 1)}")
        self._floor.setToolTip(f"Noise floor at the carrier: {format_number(spectrum.noise_floor_dbm, 1)} dBm in RBW")
        self._floor.show()
        chain = result.chains[spectrum.chain_index]
        snr = chain.snr_db_at(spectrum.point_index)
        self.set_subtitle(
            f"{span(COLORS.text_secondary, spectrum.point_label)} · "
            f"{format_frequency(spectrum.carrier_frequency_hz)} · RBW {format_frequency(spectrum.rbw_hz, 0)} · "
            f"{span(COLORS.emerald, 'SNR ' + format_number(snr, 1) + ' dB')}"
        )
        self._update_range(spectrum)
        self._plot.getPlotItem().setXRange(float(spectrum.frequency_hz[0]), float(spectrum.frequency_hz[-1]),
                                           padding=0)
        self._render_frame(force=True)
        self._update_timer()

    def _update_points(self, result: SimulationResult) -> None:
        entries: list[tuple[str, str | None]] = [("Auto point", None)]
        for chain in result.chains:
            for point in range(chain.point_count):
                entries.append((point_label(chain, point), chain.node_at(point)))
        for probe in result.probes:
            entries.append((f"{probe.label} (probe)", probe.node_id))
        key = tuple(entries)
        if key != self._points_key:
            self._points_key = key
            self._point.blockSignals(True)
            self._point.clear()
            for text, node_id in entries:
                self._point.addItem(text, node_id)
            self._point.blockSignals(False)
        index = self._point.findData(self._requested) if self._requested else 0
        if index < 0:
            self._requested = None
            index = 0
        if self._point.currentIndex() != index:
            self._point.blockSignals(True)
            self._point.setCurrentIndex(index)
            self._point.blockSignals(False)

    def _update_range(self, spectrum: SpectrumTrace) -> None:
        low = math.floor((float(np.min(spectrum.noise_dbm)) - 12.0) / 10.0) * 10.0
        # Keep the peak in the lower ~72 % of the plot so its marker label always fits above it.
        headroom = max(15.0, PEAK_HEADROOM * (spectrum.peak_dbm - low) / (1.0 - PEAK_HEADROOM))
        high = math.ceil((spectrum.peak_dbm + headroom) / 10.0) * 10.0
        if self._y_range is None or abs(self._y_range[0] - low) > 5 or abs(self._y_range[1] - high) > 5:
            self._y_range = (low, high)
            self._plot.getPlotItem().setYRange(low, high, padding=0)

    def _reset_hold(self) -> None:
        self._held = None
        self._max_hold.setData([], [])

    # ------------------------------------------------------------------- frames

    def _update_timer(self) -> None:
        running = (self._spectrum is not None and self._live_noise and not self._live.isChecked()
                   and self.isVisible())
        if running and not self._timer.isActive():
            self._timer.start()
        elif not running and self._timer.isActive():
            self._timer.stop()

    def _render_frame(self, force: bool = False) -> None:
        spectrum, linear = self._spectrum, self._linear
        if spectrum is None or linear is None:
            return
        if self._live_noise and not self._live.isChecked():
            averages = int(self._average.currentData() or 1)
            fluctuation = self._rng.gamma(averages, 1.0 / averages, size=linear.size)
            trace = 10.0 * np.log10(linear * fluctuation)
        elif force or not self._live_noise:
            trace = spectrum.total_dbm
        else:
            return
        frequency = spectrum.frequency_hz
        self._trace.setData(frequency, trace)
        if self._hold.isChecked():
            self._held = trace if self._held is None else np.maximum(self._held, trace)
            self._max_hold.setData(frequency, self._held)
        peak_index = int(np.argmax(spectrum.total_dbm))
        peak_x = float(frequency[peak_index])
        peak_y = float(trace[peak_index]) if self._live_noise else spectrum.peak_dbm
        self._peak.setData([peak_x], [peak_y + 0.8])
        self._peak_label.setText(format_dbm(spectrum.peak_dbm, 1))
        self._peak_label.setPos(peak_x, peak_y)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._update_timer()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._update_timer()
