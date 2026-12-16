from nix_scribe.lib.nix_module import NixModule, option


class I3(
    NixModule,
    prefix="services.xserver.windowManager.i3",
    claims={"i3", "dmenu", "i3status", "i3lock"},
):
    """i3 window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
