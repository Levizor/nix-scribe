from nix_scribe.lib.nix_module import NixModule, option


class Labwc(NixModule, prefix="programs.labwc", claims={"labwc"}):
    """labwc window-stacking Wayland compositor"""

    enable: bool = option(nix_default=False)
