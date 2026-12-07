from __future__ import annotations

from nix_scribe.tools.probe.providers.arch import ArchProvider
from nix_scribe.tools.probe.providers.aur import AurProvider
from nix_scribe.tools.probe.providers.base import DistroProvider, ProbeContext
from nix_scribe.tools.probe.providers.fedora import FedoraProvider
from nix_scribe.tools.probe.providers.ubuntu import UbuntuProvider


class ProviderRegistry:
    """Registry of distribution package repository providers."""

    def __init__(self) -> None:
        self._providers: dict[str, DistroProvider] = {}

    def register(self, provider: DistroProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> DistroProvider:
        if name not in self._providers:
            supported = ", ".join(self._providers.keys())
            raise ValueError(f"Unsupported distro '{name}' (supported: {supported})")
        return self._providers[name]

    def names(self) -> tuple[str, ...]:
        return tuple(self._providers.keys())

    def default_names(self) -> list[str]:
        return [p.name for p in self._providers.values() if p.default_enabled]


def create_default_registry() -> ProviderRegistry:
    """Creates a ProviderRegistry populated with built-in distro providers."""
    registry = ProviderRegistry()
    registry.register(UbuntuProvider())
    registry.register(FedoraProvider())
    registry.register(ArchProvider())
    registry.register(AurProvider())
    return registry


DEFAULT_REGISTRY = create_default_registry()

__all__ = [
    "DEFAULT_REGISTRY",
    "ArchProvider",
    "AurProvider",
    "DistroProvider",
    "FedoraProvider",
    "ProbeContext",
    "ProviderRegistry",
    "UbuntuProvider",
    "create_default_registry",
]
