from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from nix_scribe.lib.packages.models import DiscoveredPackage

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext


class PackageManager(ABC):
    name: str

    @abstractmethod
    def detect(self, context: SystemContext) -> bool:
        """Returns True if this package manager state files are present on disk."""
        pass

    @abstractmethod
    def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
        """Parses native distro state files into a list of DiscoveredPackage instances."""
        pass
