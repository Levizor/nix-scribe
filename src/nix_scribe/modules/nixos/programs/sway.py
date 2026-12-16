from nix_scribe.lib.nix_module import NixModule, option


class Sway(NixModule, prefix="programs.sway", claims={"sway"}):
    """Sway Wayland compositor"""

    enable: bool = option(nix_default=False)
