"""User preferences: a validated Pydantic model persisted as JSON."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from PySide6.QtCore import QObject, QStandardPaths, Signal

log = logging.getLogger(__name__)


class Preferences(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    # Canvas
    show_grid: bool = True
    snap_to_grid: bool = True
    grid_size: int = Field(20, ge=10, le=80)
    animate_signal_flow: bool = True
    show_level_tags: bool = True
    show_noise_meters: bool = True
    # Simulation
    recalculation_delay_ms: int = Field(40, ge=0, le=2000)
    # Spectrum analyser
    spectrum_points: int = Field(801, ge=201, le=4001)
    spectrum_live_noise: bool = True
    spectrum_averaging: int = Field(4, ge=1, le=64)


class PreferencesStore(QObject):
    """Holds the current preferences, persists them and broadcasts changes."""

    changed = Signal(object)  # Preferences

    def __init__(self, path: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._path = path or self.default_path()
        self._value = self._load()

    @staticmethod
    def default_path() -> Path:
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
        return Path(base or Path.home() / ".config" / "orbital") / "preferences.json"

    @property
    def value(self) -> Preferences:
        return self._value

    def update(self, preferences: Preferences) -> None:
        if preferences == self._value:
            return
        self._value = preferences
        self._save()
        self.changed.emit(preferences)

    def reset(self) -> None:
        self.update(Preferences())

    def _load(self) -> Preferences:
        try:
            return Preferences.model_validate(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return Preferences()
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            log.warning("Ignoring unreadable preferences file %s (%s)", self._path, exc)
            return Preferences()

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(self._value.model_dump_json(indent=2), encoding="utf-8")
        except OSError as exc:
            log.warning("Could not save preferences to %s (%s)", self._path, exc)
