from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from functools import cached_property
from types import MappingProxyType


class InstallReason(str, Enum):
    EXPLICIT = "explicit"
    PREINSTALLED = "preinstalled"
    DEPENDENCY = "dependency"


_REASON_PRIORITY = {
    InstallReason.EXPLICIT: 3,
    InstallReason.PREINSTALLED: 2,
    InstallReason.DEPENDENCY: 1,
}


@dataclass(frozen=True)
class DiscoveredPackage:
    name: str
    repository: str
    reason: InstallReason = InstallReason.EXPLICIT

    @property
    def is_explicit(self) -> bool:
        return self.reason == InstallReason.EXPLICIT

    @property
    def is_preinstalled(self) -> bool:
        return self.reason == InstallReason.PREINSTALLED

    @property
    def is_dependency(self) -> bool:
        return self.reason == InstallReason.DEPENDENCY


@dataclass(frozen=True)
class ResolvedPackage:
    name: str
    original: DiscoveredPackage
    category: str | None = None
    exact_match: bool = True

    @property
    def original_name(self) -> str:
        return self.original.name

    @property
    def repository(self) -> str:
        return self.original.repository

    @property
    def reason(self) -> InstallReason:
        return self.original.reason

    @property
    def is_explicit(self) -> bool:
        return self.original.is_explicit

    @property
    def is_preinstalled(self) -> bool:
        return self.original.is_preinstalled

    @property
    def is_dependency(self) -> bool:
        return self.original.is_dependency


class PackageState:
    """Read-only view of discovered and resolved host packages."""

    def __init__(
        self,
        packages: Iterable[ResolvedPackage],
        unmapped: Iterable[DiscoveredPackage] | None = None,
    ) -> None:
        self._packages: tuple[ResolvedPackage, ...] = tuple(packages)
        self._unmapped: tuple[DiscoveredPackage, ...] = tuple(
            sorted(unmapped or (), key=lambda p: p.name)
        )

    @property
    def resolved(self) -> tuple[ResolvedPackage, ...]:
        """All resolved packages discovered on the system."""
        return self._packages

    @property
    def unmapped(self) -> tuple[DiscoveredPackage, ...]:
        """Discovered packages that could not be mapped to Nixpkgs."""
        return self._unmapped

    @cached_property
    def by_attribute(self) -> Mapping[str, ResolvedPackage]:
        result: dict[str, ResolvedPackage] = {}
        for pkg in self._packages:
            existing = result.get(pkg.name)
            if (
                existing is None
                or _REASON_PRIORITY[pkg.reason] > _REASON_PRIORITY[existing.reason]
            ):
                result[pkg.name] = pkg
        return MappingProxyType(result)

    def has(self, attribute_name: str) -> bool:
        """Module API: check if a package exists on the system."""
        return attribute_name in self.by_attribute

    @classmethod
    def empty(cls) -> PackageState:
        return cls(packages=[], unmapped=[])
