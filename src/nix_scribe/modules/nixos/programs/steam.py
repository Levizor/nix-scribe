from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Steam(NixModule, prefix="programs.steam", claims={"steam"}):
    """Steam gaming client"""

    enable: bool = option(nix_default=False)
    extraCompatPackages: list[Any] = option(arguments={"pkgs"})
    extraPackages: list[Any] = option(arguments={"pkgs"})
    protontricks_enable: bool = option(
        "protontricks.enable",
        claims={"protontricks"},
        nix_default=False,
    )
