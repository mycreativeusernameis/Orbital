"""Ready-to-use demonstration topologies shipped with ORBITAL."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from orbital.components.registry import ComponentRegistry
from orbital.topology import serialization
from orbital.topology.graph import TopologyGraph


@dataclass(frozen=True, slots=True)
class PresetInfo:
    key: str
    title: str
    summary: str
    filename: str


PRESETS: tuple[PresetInfo, ...] = (
    PresetInfo(
        "dual_conversion",
        "Dual Conversion",
        "Ku-band LNB + second conversion to a 70 MHz IF",
        "dual_conversion.json",
    ),
    PresetInfo(
        "single_conversion_lna",
        "Single Conversion with LNA",
        "LNA, image-reject filter and one down-conversion",
        "single_conversion_lna.json",
    ),
    PresetInfo(
        "single_conversion",
        "Basic Single Conversion",
        "No LNA — feeder and mixer noise dominate",
        "single_conversion.json",
    ),
    PresetInfo(
        "high_front_end_loss",
        "High Front-End Loss",
        "25 m feeder ahead of the LNA",
        "high_front_end_loss.json",
    ),
    PresetInfo(
        "low_noise_receiver",
        "Low Noise Receiver",
        "Cryogenic X-band deep-space ground station",
        "low_noise_receiver.json",
    ),
)

DEFAULT_PRESET = "dual_conversion"


def preset_info(key: str) -> PresetInfo:
    for info in PRESETS:
        if info.key == key:
            return info
    raise KeyError(f"Unknown preset '{key}'")


def preset_text(key: str) -> str:
    return resources.files(__package__).joinpath(preset_info(key).filename).read_text(encoding="utf-8")


def load_preset(key: str, registry: ComponentRegistry) -> TopologyGraph:
    """Load a bundled preset as a new graph."""
    return serialization.loads(preset_text(key), registry)
