"""Declarative contract for baseline NixOS settings not mapped from host state."""

from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class NixDefaults(NixModule, prefix=""):
    """Nix-related settings"""

    state_version: str = option("system.stateVersion")
    experimental_features: list[str] = option("nix.settings.experimental-features")
    nixpkgs_config: dict[str, Any] = option("nixpkgs.config")
