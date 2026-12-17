from nix_scribe.lib.nix_module import NixModule, option


class Qtile(
    NixModule,
    prefix="services.xserver.windowManager.qtile",
    claims={"python313Packages.qtile", "python314Packages.qtile"},
):
    """Qtile window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
