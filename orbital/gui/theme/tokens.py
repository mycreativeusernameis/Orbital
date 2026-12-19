"""Design tokens: the single source of colours, typography and metrics.

Every widget, chart and canvas item reads its look from here, which keeps the
interface coherent and makes re-theming a one-file change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PySide6.QtGui import QColor

from orbital.components.base import ComponentCategory


@dataclass(frozen=True, slots=True)
class Colors:
    # Surfaces — deep navy / charcoal, layered from back to front.
    window: str = "#080C12"
    canvas: str = "#0A0F17"
    surface_1: str = "#0E141D"
    surface_2: str = "#131A25"
    surface_3: str = "#19212E"
    surface_4: str = "#212B3A"
    border: str = "#1C2532"
    border_strong: str = "#283345"
    border_focus: str = "#3B82F6"

    # Text
    text: str = "#E3E9F2"
    text_secondary: str = "#A1ADBF"
    text_muted: str = "#6B778B"
    text_disabled: str = "#465062"

    # Accents
    cyan: str = "#22D3EE"
    blue: str = "#3B82F6"
    blue_soft: str = "#60A5FA"
    violet: str = "#8B5CF6"
    violet_soft: str = "#A78BFA"
    fuchsia: str = "#E879F9"
    emerald: str = "#34D399"
    amber: str = "#FBBF24"
    red: str = "#F87171"
    slate: str = "#8C9BB5"

    # Canvas
    grid_minor: str = "#141C28"
    grid_major: str = "#1D2735"
    wire: str = "#3D4A5E"


COLORS: Final = Colors()

SIGNAL_COLOR: Final = COLORS.cyan
NOISE_COLOR: Final = COLORS.violet
LO_COLOR: Final = COLORS.fuchsia
SELECTION_COLOR: Final = COLORS.blue

CATEGORY_COLORS: Final[dict[ComponentCategory, str]] = {
    ComponentCategory.ANTENNAS: COLORS.cyan,
    ComponentCategory.PASSIVE: COLORS.slate,
    ComponentCategory.AMPLIFIERS: "#4F8EF7",
    ComponentCategory.FREQUENCY_CONVERSION: COLORS.violet_soft,
    ComponentCategory.OSCILLATORS: COLORS.fuchsia,
    ComponentCategory.INSTRUMENTS: COLORS.emerald,
}


@dataclass(frozen=True, slots=True)
class Metrics:
    radius_small: int = 4
    radius: int = 6
    radius_large: int = 8
    spacing: int = 8
    panel_padding: int = 12
    app_bar_height: int = 50
    font_size: int = 13
    font_size_small: int = 11
    font_size_caption: int = 10


METRICS: Final = Metrics()


def qcolor(hex_color: str, alpha: float = 1.0) -> QColor:
    """``QColor`` from a token with an optional alpha in ``[0, 1]``."""
    color = QColor(hex_color)
    color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def category_color(category: ComponentCategory) -> QColor:
    return QColor(CATEGORY_COLORS.get(category, COLORS.slate))


def rgba(hex_color: str, alpha: float) -> str:
    """CSS ``rgba()`` string for stylesheets."""
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha:.3f})"
