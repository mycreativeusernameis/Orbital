"""Preferences dialog (every option is live and persisted)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from orbital.application.preferences import Preferences
from orbital.gui.theme.fonts import caption_font, ui_font
from orbital.gui.theme.tokens import COLORS

SPECTRUM_POINTS = (401, 801, 1601, 3201)
AVERAGES = (1, 4, 16, 64)


def _caption(text: str) -> QLabel:
    label = QLabel(text)
    label.setFont(caption_font(10))
    label.setStyleSheet(f"color: {COLORS.text_muted}; padding-top: 10px;")
    return label


class SettingsDialog(QDialog):
    def __init__(self, preferences: Preferences, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(6)
        title = QLabel("Settings")
        title.setFont(ui_font(17, QFont.Weight.DemiBold))
        layout.addWidget(title)

        layout.addWidget(_caption("Canvas"))
        canvas = QFormLayout()
        canvas.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        canvas.setHorizontalSpacing(24)
        self._grid = QCheckBox("Show grid")
        self._snap = QCheckBox("Snap components to the grid")
        self._grid_size = QSpinBox()
        self._grid_size.setRange(10, 80)
        self._grid_size.setSingleStep(10)
        self._grid_size.setSuffix(" px")
        self._flow = QCheckBox("Animate signal flow along active wires")
        self._tags = QCheckBox("Show signal level tags above components")
        self._meters = QCheckBox("Show noise contribution meters")
        canvas.addRow(self._grid)
        canvas.addRow(self._snap)
        canvas.addRow("Grid spacing", self._grid_size)
        canvas.addRow(self._flow)
        canvas.addRow(self._tags)
        canvas.addRow(self._meters)
        layout.addLayout(canvas)

        layout.addWidget(_caption("Simulation"))
        simulation = QFormLayout()
        simulation.setHorizontalSpacing(24)
        self._delay = QSpinBox()
        self._delay.setRange(0, 2000)
        self._delay.setSingleStep(10)
        self._delay.setSuffix(" ms")
        self._delay.setToolTip("Edits within this window are coalesced into one recalculation")
        simulation.addRow("Recalculation debounce", self._delay)
        layout.addLayout(simulation)

        layout.addWidget(_caption("Spectrum Analyzer"))
        spectrum = QFormLayout()
        spectrum.setHorizontalSpacing(24)
        self._points = QComboBox()
        for points in SPECTRUM_POINTS:
            self._points.addItem(f"{points} points", points)
        self._averaging = QComboBox()
        for count in AVERAGES:
            self._averaging.addItem(f"{count} trace{'s' if count > 1 else ''}", count)
        self._live = QCheckBox("Live measurement noise (animated trace)")
        spectrum.addRow("Trace resolution", self._points)
        spectrum.addRow("Default averaging", self._averaging)
        spectrum.addRow(self._live)
        layout.addLayout(spectrum)
        layout.addSpacing(14)

        buttons = QHBoxLayout()
        defaults = QPushButton("Restore Defaults")
        defaults.setProperty("variant", "ghost")
        defaults.clicked.connect(lambda: self._load(Preferences()))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Apply")
        ok.setProperty("variant", "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(defaults)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        layout.addLayout(buttons)
        self._load(preferences)

    def _load(self, preferences: Preferences) -> None:
        self._grid.setChecked(preferences.show_grid)
        self._snap.setChecked(preferences.snap_to_grid)
        self._grid_size.setValue(preferences.grid_size)
        self._flow.setChecked(preferences.animate_signal_flow)
        self._tags.setChecked(preferences.show_level_tags)
        self._meters.setChecked(preferences.show_noise_meters)
        self._delay.setValue(preferences.recalculation_delay_ms)
        index = self._points.findData(preferences.spectrum_points)
        self._points.setCurrentIndex(index if index >= 0 else 1)
        index = self._averaging.findData(preferences.spectrum_averaging)
        self._averaging.setCurrentIndex(index if index >= 0 else 1)
        self._live.setChecked(preferences.spectrum_live_noise)

    def value(self) -> Preferences:
        return Preferences(
            show_grid=self._grid.isChecked(),
            snap_to_grid=self._snap.isChecked(),
            grid_size=self._grid_size.value(),
            animate_signal_flow=self._flow.isChecked(),
            show_level_tags=self._tags.isChecked(),
            show_noise_meters=self._meters.isChecked(),
            recalculation_delay_ms=self._delay.value(),
            spectrum_points=int(self._points.currentData()),
            spectrum_live_noise=self._live.isChecked(),
            spectrum_averaging=int(self._averaging.currentData()),
        )
