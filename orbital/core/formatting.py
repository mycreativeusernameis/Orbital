"""Human-readable formatting of physical quantities.

Pure string functions shared by the GUI, the console and exports so that a value is
rendered identically everywhere. A typographic minus sign (U+2212) is used for
negative numbers; non-finite values render as an em dash.
"""

from __future__ import annotations

import math
from typing import Final

MINUS: Final[str] = "−"
DASH: Final[str] = "—"

_FREQUENCY_PREFIXES: Final[tuple[tuple[float, str], ...]] = (
    (1e12, "THz"),
    (1e9, "GHz"),
    (1e6, "MHz"),
    (1e3, "kHz"),
    (1.0, "Hz"),
)


def _is_finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def format_number(value: float | None, decimals: int = 2, *, signed: bool = False) -> str:
    """Format a number with a fixed number of decimals and a typographic minus."""
    if not _is_finite(value):
        return DASH
    assert value is not None
    # Avoid "−0.00" for tiny negative values.
    if round(value, decimals) == 0:
        value = 0.0
    text = f"{value:+.{decimals}f}" if signed else f"{value:.{decimals}f}"
    return text.replace("-", MINUS)


def frequency_parts(hz: float | None, decimals: int = 3) -> tuple[str, str]:
    """Split a frequency into ``(number, unit)`` using the most readable SI prefix."""
    if not _is_finite(hz):
        return DASH, "Hz"
    assert hz is not None
    magnitude = abs(hz)
    for scale, unit in _FREQUENCY_PREFIXES:
        if magnitude >= scale:
            return format_number(hz / scale, decimals), unit
    return format_number(hz, decimals), "Hz"


def format_frequency(hz: float | None, decimals: int = 3) -> str:
    """``11.7e9`` → ``"11.700 GHz"``."""
    number, unit = frequency_parts(hz, decimals)
    return f"{number} {unit}"


def format_frequency_compact(hz: float | None, max_decimals: int = 3) -> str:
    """Like :func:`format_frequency` without trailing zeros: ``11.7e9`` → ``"11.7 GHz"``."""
    number, unit = frequency_parts(hz, max_decimals)
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return f"{number} {unit}"


def format_db(value: float | None, decimals: int = 2, unit: str = "dB", *, signed: bool = False) -> str:
    """Format a logarithmic quantity, e.g. ``"−3.01 dB"`` or ``"+12.0 dBm"``."""
    return f"{format_number(value, decimals, signed=signed)} {unit}"


def format_dbm(value: float | None, decimals: int = 1) -> str:
    return format_db(value, decimals, "dBm")


def format_temperature(kelvin: float | None, decimals: int = 1) -> str:
    return f"{format_number(kelvin, decimals)} K"


def format_percent(fraction: float | None, decimals: int = 0) -> str:
    if not _is_finite(fraction):
        return DASH
    assert fraction is not None
    return f"{format_number(fraction * 100.0, decimals)} %"


def format_duration(seconds: float) -> str:
    """Compact duration for status displays: ``"1.8 ms"``, ``"240 µs"``."""
    if seconds < 1e-3:
        return f"{seconds * 1e6:.0f} µs"
    if seconds < 1.0:
        return f"{seconds * 1e3:.1f} ms"
    return f"{seconds:.2f} s"
