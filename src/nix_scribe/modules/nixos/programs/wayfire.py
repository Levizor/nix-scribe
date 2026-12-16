from nix_scribe.lib.nix_module import NixModule, option


class Wayfire(NixModule, prefix="programs.wayfire", claims={"wayfire"}):
    """Wayfire 3D Wayland compositor"""

    enable: bool = option(nix_default=False)
