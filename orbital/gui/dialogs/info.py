"""Keyboard shortcut reference and About dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from orbital import APP_NAME, __version__
from orbital.gui.theme.fonts import caption_font, mono_font, ui_font
from orbital.gui.theme.tokens import COLORS, rgba
from orbital.gui.widgets.logo import LogoMark

SHORTCUTS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Document", (
        ("Ctrl+N", "New receiver"),
        ("Ctrl+O", "Open…"),
        ("Ctrl+S / Ctrl+Shift+S", "Save / Save as…"),
        ("Ctrl+Z / Ctrl+Shift+Z", "Undo / Redo"),
        ("Ctrl+E", "Export cascade table (CSV)"),
    )),
    ("Simulation", (
        ("F5", "Recalculate now"),
        ("F6", "Pause / resume live recalculation"),
    )),
    ("Canvas", (
        ("Drag port → port", "Connect (drag a connected input to reroute)"),
        ("Drop on a wire", "Insert component (auto-tuned)"),
        ("Del / Backspace", "Delete selection"),
        ("Ctrl+D", "Duplicate selection"),
        ("Ctrl+A", "Select all"),
        ("F2", "Rename component"),
        ("Arrows (+Shift)", "Nudge by one (five) grid steps"),
        ("Wheel / + / −", "Zoom"),
        ("F  ·  Ctrl+0", "Fit to view · 100 %"),
        ("Middle drag / Space+drag", "Pan"),
        ("Esc", "Cancel wiring / clear selection"),
    )),
    ("Panels", (
        ("Ctrl+F", "Search components"),
        ("Ctrl+J", "Toggle bottom panel"),
        ("Ctrl+,", "Settings"),
        ("F1", "This reference"),
    )),
)


def _key_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setFont(mono_font(11))
    label.setStyleSheet(
        f"color: {COLORS.text}; background: {COLORS.surface_3}; border: 1px solid {COLORS.border_strong};"
        "border-radius: 4px; padding: 2px 6px;"
    )
    return label


class ShortcutsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(4)
        title = QLabel("Keyboard Shortcuts")
        title.setFont(ui_font(17, QFont.Weight.DemiBold))
        layout.addWidget(title)
        columns = QHBoxLayout()
        columns.setSpacing(32)
        # One grid per column keeps keys and descriptions aligned across its sections.
        grids = (QGridLayout(), QGridLayout())
        rows = [0, 0]
        for index, (section, entries) in enumerate(SHORTCUTS):
            column = 1 if section == "Canvas" else 0
            grid, row = grids[column], rows[column]
            caption = QLabel(section)
            caption.setFont(caption_font(10))
            caption.setStyleSheet(f"color: {COLORS.text_muted}; padding-top: {4 if row == 0 else 14}px;")
            grid.addWidget(caption, row, 0, 1, 2)
            row += 1
            for keys, description in entries:
                grid.addWidget(_key_label(keys), row, 0, Qt.AlignmentFlag.AlignLeft)
                text = QLabel(description)
                text.setStyleSheet(f"color: {COLORS.text_secondary};")
                grid.addWidget(text, row, 1)
                row += 1
            rows[column] = row
        for grid, row in zip(grids, rows, strict=True):
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            grid.setRowStretch(row, 1)
            columns.addLayout(grid)
        layout.addLayout(columns)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addSpacing(10)
        layout.addLayout(row)


ABOUT_TEXT = f"""
<p style='color:{COLORS.text_secondary}'>Advanced satellite receiver &amp; noise simulator. Build a
receive chain on the canvas and ORBITAL computes the Friis cascade, system noise temperature,
G/T, SNR, signal levels and the frequency plan live as you edit.</p>
<p style='color:{COLORS.text_muted}'><b style='color:{COLORS.text_secondary}'>Model scope.</b>
Linear spot-frequency analysis at the carrier, with band-limited responses for filters and
amplifiers and integration over the noise bandwidth (narrowest of channel and filter ENBW).
Passive losses add (L−1)·T<sub>phys</sub>. Mixers are single-sideband converters: image noise is
reported (rejection ahead of the mixer) but not folded in. Compression is flagged against P1dB,
not simulated; impedance mismatch (VSWR) and phase noise are not modelled.</p>
"""


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setFixedWidth(500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(14)
        header.addWidget(LogoMark(44, self))
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel(APP_NAME)
        font = ui_font(20, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        title.setFont(font)
        version = QLabel(f"Version {__version__}")
        version.setStyleSheet(f"color: {COLORS.text_muted};")
        names.addWidget(title)
        names.addWidget(version)
        header.addLayout(names)
        header.addStretch(1)
        layout.addLayout(header)
        text = QLabel(ABOUT_TEXT)
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setStyleSheet(f"background: {rgba(COLORS.surface_3, 0.5)}; border-radius: 8px; padding: 4px 12px;")
        layout.addWidget(text)
        close = QPushButton("Close")
        close.setProperty("variant", "primary")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
