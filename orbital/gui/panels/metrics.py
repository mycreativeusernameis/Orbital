"""KPI dashboard: system figures of merit with animated values and change indicators."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from orbital.core.formatting import MINUS, format_dbm, format_frequency, format_number, format_temperature
from orbital.engine.results import ChainResult, SimulationResult
from orbital.gui.theme.fonts import caption_font, mono_font, ui_font
from orbital.gui.theme.tokens import COLORS


@dataclass(frozen=True, slots=True)
class KpiSpec:
    key: str
    caption: str
    unit: str
    decimals: int
    accent: str
    better: int
    """+1: higher is better, −1: lower is better, 0: neutral."""
    value: Callable[[ChainResult], float]
    detail: Callable[[ChainResult], str]
    tooltip: str


def _nf_detail(chain: ChainResult) -> str:
    return f"Te,rx {format_temperature(chain.kpis.receiver_noise_temperature_k)}"


def _tsys_detail(chain: ChainResult) -> str:
    k = chain.kpis
    return f"Ta {format_number(k.antenna_noise_temperature_k, 0)} + Trx {format_number(k.receiver_noise_temperature_k, 1)}"


def _snr_detail(chain: ChainResult) -> str:
    k = chain.kpis
    return f"in {format_number(k.input_snr_db, 1)} dB · {MINUS}{format_number(k.snr_degradation_db, 2)} dB"


def _gain_detail(chain: ChainResult) -> str:
    return f"Pout {format_dbm(chain.kpis.output_signal_power_dbm, 1)}"


def _gt_detail(chain: ChainResult) -> str:
    return f"C/N0 {format_number(chain.kpis.carrier_to_noise_density_db_hz, 1)} dB·Hz"


def _noise_detail(chain: ChainResult) -> str:
    k = chain.kpis
    return f"B {format_frequency(k.noise_bandwidth_hz, 1)} · in {format_dbm(k.input_noise_power_dbm, 1)}"


KPI_SPECS: tuple[KpiSpec, ...] = (
    KpiSpec("nf", "Composite NF", "dB", 2, COLORS.violet_soft, -1,
            lambda c: c.kpis.composite_noise_figure_db, _nf_detail,
            "Cascade noise figure of the receiver (Friis), antenna excluded."),
    KpiSpec("tsys", "System Noise Temp", "K", 1, COLORS.violet, -1,
            lambda c: c.kpis.system_noise_temperature_k, _tsys_detail,
            "T_sys = T_antenna + T_receiver, referred to the antenna terminals."),
    KpiSpec("snr", "Output SNR", "dB", 2, COLORS.emerald, 1,
            lambda c: c.kpis.output_snr_db, _snr_detail,
            "Signal-to-noise ratio in the channel bandwidth at the receiver output."),
    KpiSpec("gain", "Total Gain", "dB", 2, COLORS.blue_soft, 0,
            lambda c: c.kpis.total_gain_db, _gain_detail,
            "Net gain from the antenna terminals to the receiver output."),
    KpiSpec("gt", "G/T", "dB/K", 2, COLORS.cyan, 1,
            lambda c: c.kpis.g_over_t_db_k, _gt_detail,
            "Figure of merit: antenna gain over system noise temperature."),
    KpiSpec("noise", "Noise Power", "dBm", 1, COLORS.fuchsia, 0,
            lambda c: c.kpis.output_noise_power_dbm, _noise_detail,
            "k·T_sys·B·G: integrated noise power in the noise bandwidth at the output."),
)


class _AccentBar(QWidget):
    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(3, 12)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawRoundedRect(QRectF(self.rect()), 1.5, 1.5)


class KpiTile(QFrame):
    def __init__(self, spec: KpiSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setObjectName("kpiTile")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#kpiTile {{ background: {COLORS.surface_2}; border: 1px solid {COLORS.border}; border-radius: 8px; }}"
            f"#kpiTile:hover {{ border-color: {COLORS.border_strong}; }}"
        )
        self.setToolTip(spec.tooltip)
        self.setMinimumHeight(82)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 9, 10, 9)
        layout.setSpacing(3)

        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(_AccentBar(spec.accent))
        caption = QLabel(spec.caption)
        caption.setFont(caption_font(9))
        caption.setStyleSheet(f"color: {COLORS.text_muted};")
        header.addWidget(caption)
        header.addStretch(1)
        layout.addLayout(header)

        value_row = QHBoxLayout()
        value_row.setSpacing(5)
        self._value = QLabel("—")
        self._value.setFont(mono_font(21, QFont.Weight.DemiBold))
        self._unit = QLabel(spec.unit)
        self._unit.setFont(ui_font(11))
        self._unit.setStyleSheet(f"color: {COLORS.text_muted}; padding-top: 6px;")
        value_row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBottom)
        value_row.addWidget(self._unit, 0, Qt.AlignmentFlag.AlignBottom)
        value_row.addStretch(1)
        layout.addLayout(value_row)

        self._detail = QLabel()
        self._detail.setFont(ui_font(11))
        self._detail.setStyleSheet(f"color: {COLORS.text_muted};")
        layout.addWidget(self._detail)

        self._shown: float | None = None
        self._target: float | None = None
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(420)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._render_value)
        # After an edit the detail line briefly reports the change instead (full tile width,
        # so neither the caption nor the value is ever squeezed).
        self._detail_text = ""
        self._delta_timer = QTimer(self)
        self._delta_timer.setSingleShot(True)
        self._delta_timer.timeout.connect(self._restore_detail)

    def _render_value(self, value: object) -> None:
        self._shown = float(value)  # type: ignore[arg-type]
        self._value.setText(format_number(self._shown, self.spec.decimals))

    def set_chain(self, chain: ChainResult | None, *, show_delta: bool) -> None:
        if chain is None:
            self._animation.stop()
            self._shown = self._target = None
            self._value.setText("—")
            self._value.setStyleSheet(f"color: {COLORS.text_disabled};")
            self._delta_timer.stop()
            self._set_detail("no complete chain")
            return
        value = self.spec.value(chain)
        self._set_detail(self.spec.detail(chain))
        if not math.isfinite(value):
            self._value.setText("—")
            return
        self._value.setStyleSheet(f"color: {COLORS.text};")
        previous = self._target
        self._target = value
        if previous is None or self._shown is None:
            self._render_value(value)
        elif not math.isclose(previous, value, rel_tol=0, abs_tol=10 ** -(self.spec.decimals + 2)):
            self._animation.stop()
            self._animation.setStartValue(self._shown)
            self._animation.setEndValue(value)
            self._animation.start()
            if show_delta:
                self._show_delta(value - previous, previous)

    def _set_detail(self, text: str) -> None:
        self._detail_text = text
        if not self._delta_timer.isActive():
            self._detail.setText(text)

    def _restore_detail(self) -> None:
        self._detail.setText(self._detail_text)

    def _show_delta(self, delta: float, previous: float) -> None:
        if abs(delta) < 0.5 * 10 ** -self.spec.decimals:
            return
        arrow = "▲" if delta > 0 else "▼"
        if self.spec.better == 0:
            color = COLORS.text_secondary
        else:
            color = COLORS.emerald if (delta > 0) == (self.spec.better > 0) else COLORS.red
        decimals = self.spec.decimals
        self._detail.setText(
            f"<span style='color:{color}'>{arrow} {format_number(abs(delta), decimals)} {self.spec.unit}</span>"
            f"<span style='color:{COLORS.text_muted}'> · was {format_number(previous, decimals)}</span>"
        )
        self._delta_timer.start(4000)


class MetricsPanel(QFrame):
    """Right-column dashboard of the primary chain's KPIs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("System Performance")
        title.setFont(caption_font(10))
        title.setStyleSheet(f"color: {COLORS.text_muted};")
        self._scope = QLabel()
        self._scope.setFont(ui_font(11))
        self._scope.setStyleSheet(f"color: {COLORS.text_muted};")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._scope)
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setSpacing(8)
        self._tiles = [KpiTile(spec) for spec in KPI_SPECS]
        for index, tile in enumerate(self._tiles):
            grid.addWidget(tile, index // 2, index % 2)
        layout.addLayout(grid)
        self._baseline = True

    def reset_baseline(self) -> None:
        """The next result is a new document: animate, but do not show change deltas."""
        self._baseline = True

    def set_result(self, result: SimulationResult) -> None:
        chain = result.primary
        show_delta = not self._baseline
        self._baseline = chain is None
        for tile in self._tiles:
            tile.set_chain(chain, show_delta=show_delta)
        if chain is None:
            self._scope.setText("")
        else:
            self._scope.setText(f"{chain.source.label} → {chain.stages[-1].label if chain.stages else '—'}"
                                + ("" if chain.complete else "  (incomplete)"))

    def value_of(self, key: str) -> str:
        """Displayed text of a KPI tile (used by tests)."""
        for tile in self._tiles:
            if tile.spec.key == key:
                return tile._value.text()  # noqa: SLF001
        raise KeyError(key)
