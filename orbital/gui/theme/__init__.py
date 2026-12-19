"""Visual identity: tokens, fonts, icons and the application stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from orbital.gui.theme.fonts import ui_font
from orbital.gui.theme.stylesheet import build_stylesheet
from orbital.gui.theme.tokens import COLORS, METRICS


def apply_theme(app: QApplication) -> None:
    """Install the Fusion base style, a matching dark palette, fonts and the QSS."""
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: COLORS.window,
        QPalette.ColorRole.WindowText: COLORS.text,
        QPalette.ColorRole.Base: COLORS.surface_3,
        QPalette.ColorRole.AlternateBase: COLORS.surface_2,
        QPalette.ColorRole.ToolTipBase: COLORS.surface_3,
        QPalette.ColorRole.ToolTipText: COLORS.text,
        QPalette.ColorRole.PlaceholderText: COLORS.text_muted,
        QPalette.ColorRole.Text: COLORS.text,
        QPalette.ColorRole.Button: COLORS.surface_3,
        QPalette.ColorRole.ButtonText: COLORS.text,
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Highlight: COLORS.blue,
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.Link: COLORS.blue_soft,
        QPalette.ColorRole.Mid: COLORS.border_strong,
        QPalette.ColorRole.Dark: COLORS.window,
        QPalette.ColorRole.Shadow: "#000000",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(COLORS.text_disabled))
    app.setPalette(palette)
    app.setFont(ui_font(METRICS.font_size))
    app.setStyleSheet(build_stylesheet())
