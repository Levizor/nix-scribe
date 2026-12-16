from nix_scribe.lib.nix_module import NixModule, option


class Xmonad(
    NixModule,
    prefix="services.xserver.windowManager.xmonad",
    claims={"haskellPackages.xmonad", "xmonad-with-packages"},
):
    """XMonad window manager NixOS configuration."""

    enable: bool = option(nix_default=False)
