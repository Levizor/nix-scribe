from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, runtime_checkable

from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.ir import SystemConfiguration


class ModularizationLevel(Enum):
    """Controls how exporters split configuration options across output files."""

    SINGLE_FILE = 0
    HIGH_LEVEL = 1
    COMPONENT_LEVEL = 2


@dataclass(frozen=True)
class ExportOptions:
    """Explicit formatting and layout options for exporters and NixRenderer."""

    include_comments: bool = True
    flat: bool = False
    indent: str = "  "
    modularization: ModularizationLevel = ModularizationLevel.SINGLE_FILE


class UnknownExporterError(ValueError):
    """Raised when requesting an export format that is not registered."""


@runtime_checkable
class ConfigExporter(Protocol):
    """Protocol implemented by configuration export backends."""

    name: str
    description: str

    def export(
        self,
        config: SystemConfiguration,
        options: ExportOptions | None = None,
    ) -> FileTree: ...


class ExporterRegistry:
    """Registry mapping export format names to ConfigExporter instances."""

    def __init__(self, exporters: Iterable[ConfigExporter] = ()) -> None:
        self._exporters: dict[str, ConfigExporter] = {}
        for exporter in exporters:
            self.register(exporter)

    def register(self, exporter: ConfigExporter) -> None:
        self._exporters[exporter.name] = exporter

    def unregister(self, name: str) -> None:
        self._exporters.pop(name, None)

    def get(self, name: str) -> ConfigExporter:
        if name not in self._exporters:
            available = ", ".join(sorted(self._exporters)) or "<none>"
            raise UnknownExporterError(
                f"Unknown export format '{name}'. Available formats: {available}"
            )
        return self._exporters[name]

    def names(self) -> list[str]:
        return sorted(self._exporters)

    def all(self) -> list[ConfigExporter]:
        return [self._exporters[name] for name in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._exporters


EXPORTER_REGISTRY = ExporterRegistry()


def register_exporter(exporter: ConfigExporter) -> ConfigExporter:
    """Registers an exporter on the default global ExporterRegistry."""
    EXPORTER_REGISTRY.register(exporter)
    return exporter


def unregister_exporter(name: str) -> None:
    """Removes an exporter by format name from the default global registry."""
    EXPORTER_REGISTRY.unregister(name)


def get_exporter(name: str) -> ConfigExporter:
    """Retrieves an exporter by format name from the default global registry."""
    return EXPORTER_REGISTRY.get(name)


def list_exporters() -> list[ConfigExporter]:
    """Lists all exporters registered on the default global registry."""
    return EXPORTER_REGISTRY.all()
