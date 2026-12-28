from __future__ import annotations

from abc import ABC, abstractmethod

from nix_scribe.lib.packages.models import DiscoveredPackage, ResolvedPackage


class PackageResolver(ABC):
    @abstractmethod
    def resolve(self, package: DiscoveredPackage) -> ResolvedPackage | None:
        """Resolves a DiscoveredPackage into a canonical ResolvedPackage."""
        pass

    def resolve_many(
        self, packages: list[DiscoveredPackage]
    ) -> tuple[list[ResolvedPackage], list[DiscoveredPackage]]:
        """Resolves a list of DiscoveredPackage instances, returning resolved packages and unmapped discovered packages."""
        resolved: list[ResolvedPackage] = []
        unmapped: list[DiscoveredPackage] = []

        for pkg in packages:
            res = self.resolve(pkg)
            if res is not None:
                resolved.append(res)
            else:
                unmapped.append(pkg)

        return resolved, unmapped
