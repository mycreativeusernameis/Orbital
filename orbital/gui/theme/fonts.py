"""Font selection with graceful fallbacks across Linux, Windows and macOS."""

from __future__ import annotations

from functools import cache

from PySide6.QtGui import QFont, QFontDatabase

UI_FAMILIES = ("Inter", "Inter Variable", "IBM Plex Sans", "Segoe UI Variable Text", "Segoe UI",
               "Ubuntu Sans", "Noto Sans", "Cantarell", "Helvetica Neue", "Arial")
MONO_FAMILIES = ("JetBrains Mono", "Cascadia Mono", "IBM Plex Mono", "SF Mono", "Consolas",
                 "Ubuntu Sans Mono", "Noto Sans Mono", "DejaVu Sans Mono", "Courier New")


@cache
def _available() -> frozenset[str]:
    return frozenset(QFontDatabase.families())


@cache
def ui_family() -> str:
    return next((f for f in UI_FAMILIES if f in _available()), QFont().defaultFamily())


@cache
def mono_family() -> str:
    fallback = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    return next((f for f in MONO_FAMILIES if f in _available()), fallback)


def ui_font(pixel_size: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(ui_family())
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    return font


def mono_font(pixel_size: int = 12, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(mono_family())
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def caption_font(pixel_size: int = 10) -> QFont:
    """Small, letter-spaced, semibold — section captions and KPI labels."""
    font = ui_font(pixel_size, QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    return font
