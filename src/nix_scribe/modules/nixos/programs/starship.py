from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Starship(NixModule, prefix="programs.starship", claims={"starship"}):
    """Starship shell prompt NixOS configuration."""

    enable: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
