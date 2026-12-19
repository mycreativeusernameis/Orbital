"""Canvas geometry constants and cached fonts."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Final

from PySide6.QtGui import QFont

from orbital.gui.theme.fonts import mono_font, ui_font

GRID: Final[int] = 20
GRID_MAJOR_EVERY: Final[int] = 5

NODE_WIDTH: Final[float] = 160.0
NODE_HEIGHT: Final[float] = 96.0
PROBE_WIDTH: Final[float] = 160.0
PROBE_HEIGHT: Final[float] = 96.0
NODE_RADIUS: Final[float] = 7.0
PORT_RADIUS: Final[float] = 5.0

FLOW_SPEED_PX_S: Final[float] = 150.0
PARTICLE_SPACING_PX: Final[float] = 85.0
ANIMATION_INTERVAL_MS: Final[int] = 33
TAG_HEIGHT: Final[float] = 18.0
TAG_GAP: Final[float] = 8.0


@dataclass(slots=True)
class CanvasOptions:
    """Live canvas display options (mirrors the relevant user preferences)."""

    show_grid: bool = True
    snap_to_grid: bool = True
    grid_size: int = GRID
    animate_flow: bool = True
    show_level_tags: bool = True
    show_noise_meters: bool = True

    def snap(self, x: float, y: float) -> tuple[float, float]:
        if not self.snap_to_grid:
            return x, y
        g = self.grid_size
        return round(x / g) * g, round(y / g) * g


@cache
def label_font() -> QFont:
    return ui_font(13, QFont.Weight.DemiBold)


@cache
def type_font() -> QFont:
    return ui_font(11)


@cache
def key_font() -> QFont:
    return ui_font(10, QFont.Weight.Medium)


@cache
def value_font() -> QFont:
    return mono_font(11)


@cache
def tag_font() -> QFont:
    return mono_font(10, QFont.Weight.Medium)


@cache
def reading_font() -> QFont:
    return mono_font(16, QFont.Weight.DemiBold)


@cache
def port_label_font() -> QFont:
    return ui_font(8, QFont.Weight.DemiBold)
