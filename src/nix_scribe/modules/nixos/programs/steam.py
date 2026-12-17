from nix_scribe.lib.nix_module import NixModule, option


class Steam(NixModule, prefix="programs.steam", claims={"steam"}):
    """Steam gaming client"""

    enable: bool = option(nix_default=False)
    protontricks_enable: bool = option(
        "protontricks.enable",
        claims={"protontricks"},
        nix_default=False,
    )
