"""Level diagram: carrier and in-channel noise power along the chain, SNR as the gap."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtWidgets import QLabel, QWidget

from orbital.core.formatting import MINUS, format_dbm, format_number
from orbital.engine.results import SimulationResult
from orbital.gui.theme.fonts import ui_font
from orbital.gui.theme.tokens import COLORS, NOISE_COLOR, SIGNAL_COLOR
from orbital.visualization.chart_style import (
    CategoryTicks,
    ChartCard,
    brush,
    make_plot,
    pen,
    set_plot_empty,
    span,
)


class SignalChart(ChartCard):
    def __init__(self, parent: QWidget | None = None) -> None:
        self._plot = make_plot(left="Power (dBm)")
        super().__init__("Signal & Noise Levels", self._plot, parent)
        item = self._plot.getPlotItem()
        self._signal = item.plot(pen=pen(SIGNAL_COLOR, 2.0), symbol="o", symbolSize=6,
                                 symbolBrush=brush(SIGNAL_COLOR, 1.0), symbolPen=pen(COLORS.canvas, 1.0))
        self._noise = item.plot(pen=pen(NOISE_COLOR, 1.6), symbol="o", symbolSize=5,
                                symbolBrush=brush(COLORS.violet_soft, 1.0), symbolPen=pen(COLORS.canvas, 1.0))
        self._gap = pg.FillBetweenItem(self._signal, self._noise, brush=brush(COLORS.emerald, 0.07))
        item.addItem(self._gap)
        self._gap.setZValue(-5)
        # The legend lives in the card header so it can never cover the curves.
        legend = QLabel(
            f"{span(SIGNAL_COLOR, '━━')} Carrier&nbsp;&nbsp;&nbsp;{span(NOISE_COLOR, '━━')} Noise in B"
        )
        legend.setFont(ui_font(10))
        legend.setStyleSheet(f"color: {COLORS.text_muted};")
        self.controls.addWidget(legend)
        self._legend = legend
        self._ticks = CategoryTicks(self._plot)
        self._empty = pg.TextItem("No analysable chain", color=COLORS.text_muted, anchor=(0.5, 0.5))
        item.addItem(self._empty)
        self._empty.hide()

    def set_result(self, result: SimulationResult) -> None:
        item = self._plot.getPlotItem()
        chain = result.primary
        if chain is None:
            self._signal.setData([], [])
            self._noise.setData([], [])
            self._empty.show()
            self._empty.setPos(0.5, 0.5)
            item.setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
            self._ticks.clear()
            self._legend.hide()
            set_plot_empty(self._plot, True)
            self.set_subtitle(span(COLORS.text_muted, "Connect an antenna to a receiver chain"))
            return
        self._empty.hide()
        self._legend.show()
        set_plot_empty(self._plot, False)
        points = range(chain.point_count)
        x = list(points)
        signal = [chain.signal_dbm_at(p) for p in points]
        noise = [chain.noise_dbm_at(p) for p in points]
        self._signal.setData(x, signal)
        self._noise.setData(x, noise)
        item.setXRange(-0.6, len(x) - 0.4, padding=0)
        self._ticks.set_labels([chain.label_at(p) for p in points])
        low = min(noise) - 8.0
        high = max(signal) + 10.0
        item.setYRange(low, high, padding=0)
        kpis = chain.kpis
        self.set_subtitle(
            f"SNR {format_number(kpis.input_snr_db, 1)} → {span(COLORS.emerald, format_number(kpis.output_snr_db, 1))} dB"
            f" ({MINUS}{format_number(kpis.snr_degradation_db, 2)}) · Pout "
            f"{span(SIGNAL_COLOR, format_dbm(kpis.output_signal_power_dbm, 1))}"
        )
