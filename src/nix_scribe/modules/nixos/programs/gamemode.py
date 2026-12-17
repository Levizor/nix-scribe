from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Gamemode(NixModule, prefix="programs.gamemode", claims={"gamemode"}):
    """GameMode system performance optimiser"""

    enable: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
