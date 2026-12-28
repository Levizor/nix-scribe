from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option


class LimineStyleGraphicalTerminal(NixModule):
    enable: bool = option(nix_default=True)
    background: str = option()
    brightBackground: str = option()
    brightForeground: str = option()
    brightPalette: str = option()
    font_scale: str = option("font.scale")
    font_spacing: int = option("font.spacing")
    foreground: str = option()
    margin: int = option()
    marginGradient: int = option()
    palette: str = option()


class LimineStyleInterface(NixModule):
    branding: str = option()
    brandingColor: str = option()
    helpColor: str = option()
    helpColorBright: str = option()
    helpHidden: bool = option(nix_default=False)
    resolution: str = option()


class LimineStyle(NixModule):
    backdrop: str = option()
    graphicalTerminal: LimineStyleGraphicalTerminal = option()
    interface: LimineStyleInterface = option()
    wallpaperStyle: str = option(nix_default="stretched")
    wallpapers: list[Asset] = option()


class Limine(NixModule, prefix="boot.loader.limine", claims={"limine"}):
    """Limine Bootloader Configuration"""

    enable: bool = option(nix_default=False)
    biosSupport: bool = option()
    efiSupport: bool = option()
    enableEditor: bool = option(nix_default=False)
    extraConfig: str = option(nix_default="")
    panicOnChecksumMismatch: bool = option(nix_default=False)
    resolution: str = option()
    style: LimineStyle = option()
