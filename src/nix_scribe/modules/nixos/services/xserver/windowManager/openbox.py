from nix_scribe.lib.nix_module import NixModule, option


class Openbox(
    NixModule,
    prefix="services.xserver.windowManager.openbox",
    claims={"openbox"},
):
    """Openbox window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
