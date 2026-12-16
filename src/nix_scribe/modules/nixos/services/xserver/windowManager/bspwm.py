from nix_scribe.lib.nix_module import NixModule, option


class Bspwm(
    NixModule,
    prefix="services.xserver.windowManager.bspwm",
    claims={"bspwm", "sxhkd"},
):
    """bspwm window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
