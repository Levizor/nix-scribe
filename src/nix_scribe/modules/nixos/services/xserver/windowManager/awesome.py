from nix_scribe.lib.nix_module import NixModule, option


class Awesome(
    NixModule,
    prefix="services.xserver.windowManager.awesome",
    claims={"awesome"},
):
    """Awesome window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
