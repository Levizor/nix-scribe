from nix_scribe.lib.nix_module import NixModule, option


class Gamescope(
    NixModule,
    prefix="programs.gamescope",
    claims={"gamescope"},
):
    """Gamescope SteamOS session compositing window manager."""

    enable: bool = option(nix_default=False)
    enableWsi: bool = option(nix_default=False, claims={"gamescope-wsi"})
