from nix_scribe.lib.nix_module import NixModule, option


class Niri(NixModule, prefix="programs.niri", claims={"niri"}):
    """Niri scrollable-tiling Wayland compositor"""

    enable: bool = option(nix_default=False)
