from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Generic, Protocol, TypeVar, runtime_checkable

from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.ir import SystemConfiguration


class _NamedItem(Protocol):
    name: str


ItemT = TypeVar("ItemT", bound=_NamedItem)


class NamedRegistry(Generic[ItemT]):
    """Generic name-indexed registry shared by exporters and secrets handlers."""

    label: str = "item"
    error_cls: type[ValueError] = ValueError

    def __init__(self, items: Iterable[ItemT] = ()) -> None:
        self._items: dict[str, ItemT] = {}
        for item in items:
            self.register(item)

    def register(self, item: ItemT) -> None:
        self._items[item.name] = item

    def unregister(self, name: str) -> None:
        self._items.pop(name, None)

    def get(self, name: str) -> ItemT:
        if name not in self._items:
            available = ", ".join(sorted(self._items)) or "<none>"
            raise self.error_cls(
                f"Unknown {self.label} '{name}'. Available {self.label}s: {available}"
            )
        return self._items[name]

    def names(self) -> list[str]:
        return sorted(self._items)

    def all(self) -> list[ItemT]:
        return [self._items[name] for name in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._items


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


class ExporterRegistry(NamedRegistry[ConfigExporter]):
    """Registry mapping export format names to ConfigExporter instances."""

    label = "export format"
    error_cls = UnknownExporterError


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
