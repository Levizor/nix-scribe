from nix_scribe.lib.nix_module import NixModule, option


class Appimage(
    NixModule,
    prefix="programs.appimage",
    claims={"appimage-run"},
):
    """AppImage runtime and binfmt integration."""

    enable: bool = option(nix_default=False)
    binfmt: bool = option(nix_default=False)
