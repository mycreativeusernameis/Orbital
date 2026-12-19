"""Noise propagation: how each stage builds up the system noise temperature.

A waterfall of input-referred contributions: the antenna's T_a first, then each
stage's Te_k / (G_1…G_k−1). The final bar top is T_sys. A line shows the cumulative
noise figure of the receiver up to each stage.
"""

from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from orbital.core.formatting import format_number, format_percent
from orbital.engine.results import SimulationResult
from orbital.gui.theme.fonts import mono_font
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

LABEL_THRESHOLD = 0.04


class NoiseChart(ChartCard):
    def __init__(self, parent: QWidget | None = None) -> None:
        self._plot = make_plot(left="Input-referred T (K)")
        super().__init__("Noise Temperature Build-up", self._plot, parent)
        item = self._plot.getPlotItem()
        item.showGrid(x=False, y=True, alpha=0.10)
        self._bars = pg.BarGraphItem(x=[], height=[], width=0.62, y0=[])
        item.addItem(self._bars)
        self._total = pg.InfiniteLine(angle=0, pen=pen(COLORS.violet_soft, 1.0, alpha=0.6, style=Qt.PenStyle.DashLine),
                                      label="", labelOpts={"position": 0.97, "color": COLORS.violet_soft,
                                                           "anchors": [(1, 1), (1, 1)]})
        item.addItem(self._total)
        self._labels: list[pg.TextItem] = []
        self._ticks = CategoryTicks(self._plot)
        self._empty = pg.TextItem("No analysable chain", color=COLORS.text_muted, anchor=(0.5, 0.5))
        item.addItem(self._empty)
        self._empty.hide()

    def set_result(self, result: SimulationResult) -> None:
        item = self._plot.getPlotItem()
        chain = result.primary
        for label in self._labels:
            item.removeItem(label)
        self._labels.clear()
        if chain is None:
            self._bars.setOpts(x=[], height=[], y0=[])
            self._total.hide()
            self._empty.show()
            self._empty.setPos(0.5, 0.5)
            item.setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
            self._ticks.clear()
            set_plot_empty(self._plot, True)
            self.set_subtitle(span(COLORS.text_muted, "Connect an antenna to a receiver chain"))
            return
        self._empty.hide()
        set_plot_empty(self._plot, False)
        t_sys = chain.kpis.system_noise_temperature_k
        names = [chain.source.label] + [stage.label for stage in chain.stages]
        ids = [chain.source.node_id] + [stage.node_id for stage in chain.stages]
        contributions = [chain.source.antenna_temperature_k] + [stage.contribution_k for stage in chain.stages]
        bottoms, heights, colors = [], [], []
        running = 0.0
        for node_id, value in zip(ids, contributions, strict=True):
            bottoms.append(running)
            heights.append(value)
            running += value
            if node_id == chain.source.node_id:
                colors.append(brush(SIGNAL_COLOR, 0.55))
            elif node_id == chain.kpis.dominant_contributor_id:
                colors.append(brush(COLORS.fuchsia, 0.85))
            else:
                colors.append(brush(NOISE_COLOR, 0.75))
        x = list(range(len(names)))
        self._bars.setOpts(x=x, height=heights, y0=bottoms, brushes=colors, pens=[pen(COLORS.canvas, 0.5)] * len(x))
        for index, value in enumerate(contributions):
            fraction = value / t_sys if t_sys > 0 else 0.0
            if fraction < LABEL_THRESHOLD:
                continue
            text = pg.TextItem(format_percent(fraction, 0), color=COLORS.text_secondary, anchor=(0.5, 1.15))
            text.setFont(mono_font(10))
            text.setPos(index, bottoms[index] + value)
            item.addItem(text)
            self._labels.append(text)
        self._total.setValue(t_sys)
        self._total.label.setFormat(f"T_sys {format_number(t_sys, 1)} K")
        self._total.show()
        item.setXRange(-0.7, len(names) - 0.3, padding=0)
        self._ticks.set_labels(names)
        item.setYRange(0, t_sys * 1.22, padding=0)
        dominant = chain.kpis.dominant_contributor_label
        self.set_subtitle(
            f"{span(COLORS.violet_soft, 'T_sys ' + format_number(t_sys, 1) + ' K')} · NF "
            f"{format_number(chain.kpis.composite_noise_figure_db, 2)} dB · dominant "
            f"{span(COLORS.fuchsia, dominant)} {format_percent(chain.kpis.dominant_contribution_fraction, 0)}"
        )
