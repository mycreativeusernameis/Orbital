"""Component registry and plugin discovery.

Built-in components are discovered by importing every module of the
``orbital.components`` package and collecting classes decorated with
:func:`component`. Third-party packages can contribute components through the
``orbital.components`` entry-point group, each entry point resolving to a
:class:`ComponentDefinition` subclass. Neither path requires touching the engine.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from collections.abc import Iterator
from importlib import metadata
from typing import TypeVar

from orbital.components.base import ComponentCategory, ComponentDefinition, PortSpec
from orbital.core.errors import UnknownComponentError

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "orbital.components"
_MARKER = "__orbital_component__"

D = TypeVar("D", bound=type[ComponentDefinition])


def component(cls: D) -> D:
    """Class decorator marking a concrete definition for automatic discovery."""
    setattr(cls, _MARKER, True)
    return cls


class ComponentRegistry:
    """Maps ``type_id`` → component definition (one shared instance per type)."""

    def __init__(self) -> None:
        self._definitions: dict[str, ComponentDefinition] = {}

    # -- registration -------------------------------------------------------

    def register(self, definition: ComponentDefinition | type[ComponentDefinition]) -> ComponentDefinition:
        instance = definition() if isinstance(definition, type) else definition
        type_id = instance.type_id
        if type_id in self._definitions:
            raise ValueError(f"Component type '{type_id}' is already registered")
        self._validate_definition(instance)
        self._definitions[type_id] = instance
        return instance

    @staticmethod
    def _validate_definition(definition: ComponentDefinition) -> None:
        names = [port.name for port in definition.ports]
        if len(names) != len(set(names)):
            raise ValueError(f"{definition.type_id}: duplicate port names")
        definition.default_params()  # defaults must validate

    def discover_package(self, package_name: str = "orbital.components") -> int:
        """Import all modules of a package and register marked definitions."""
        package = importlib.import_module(package_name)
        count = 0
        for module_info in pkgutil.iter_modules(package.__path__, package_name + "."):
            module = importlib.import_module(module_info.name)
            for value in vars(module).values():
                if (
                    isinstance(value, type)
                    and issubclass(value, ComponentDefinition)
                    and value.__dict__.get(_MARKER, False)
                    and value.__module__ == module.__name__
                ):
                    self.register(value)
                    count += 1
        return count

    def discover_entry_points(self, group: str = ENTRY_POINT_GROUP) -> int:
        """Register definitions published by installed plugin distributions."""
        count = 0
        for entry_point in metadata.entry_points(group=group):
            try:
                loaded = entry_point.load()
                if not (isinstance(loaded, type) and issubclass(loaded, ComponentDefinition)):
                    raise TypeError("entry point does not resolve to a ComponentDefinition subclass")
                self.register(loaded)
                count += 1
            except Exception:  # a broken plugin must not prevent start-up
                log.exception("Failed to load component plugin '%s'", entry_point.name)
        return count

    @classmethod
    def with_builtin_components(cls, *, include_plugins: bool = True) -> ComponentRegistry:
        registry = cls()
        registry.discover_package()
        if include_plugins:
            registry.discover_entry_points()
        return registry

    # -- queries ------------------------------------------------------------

    def get(self, type_id: str) -> ComponentDefinition:
        try:
            return self._definitions[type_id]
        except KeyError:
            raise UnknownComponentError(type_id) from None

    def ports_of(self, type_id: str) -> tuple[PortSpec, ...]:
        """:class:`~orbital.topology.graph.PortResolver` implementation."""
        return self.get(type_id).ports

    def __contains__(self, type_id: object) -> bool:
        return type_id in self._definitions

    def __iter__(self) -> Iterator[ComponentDefinition]:
        return iter(self.sorted())

    def __len__(self) -> int:
        return len(self._definitions)

    def sorted(self) -> list[ComponentDefinition]:
        return sorted(
            self._definitions.values(),
            key=lambda d: (d.category.order, d.order, d.display_name),
        )

    def by_category(self) -> dict[ComponentCategory, list[ComponentDefinition]]:
        grouped: dict[ComponentCategory, list[ComponentDefinition]] = {c: [] for c in ComponentCategory}
        for definition in self.sorted():
            grouped[definition.category].append(definition)
        return grouped
