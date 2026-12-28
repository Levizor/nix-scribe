from nix_scribe.lib.nix_module import NixModule, option


class FontconfigAliasesEntry(NixModule):
    accept: list[str] = option()
    binding: str = option(nix_default="same")
    default: list[str] = option()
    prefer: list[str] = option()


class FontconfigDefaultFonts(NixModule):
    emoji: list[str] = option(nix_default=["Noto Color Emoji"])
    monospace: list[str] = option(nix_default=["DejaVu Sans Mono"])
    sansSerif: list[str] = option(nix_default=["DejaVu Sans"])
    serif: list[str] = option(nix_default=["DejaVu Serif"])


class FontconfigHinting(NixModule):
    enable: bool = option(nix_default=True)
    autohint: bool = option(nix_default=False)
    style: str = option(nix_default="slight")


class Fontconfig(
    NixModule,
    prefix="fonts.fontconfig",
    claims={"fontconfig"},
):
    """System-wide Fontconfig rendering and default font configuration."""

    enable: bool = option(nix_default=True)
    aliases: dict[str, FontconfigAliasesEntry] = option()
    allowBitmaps: bool = option(nix_default=True)
    antialias: bool = option(nix_default=True)
    defaultFonts: FontconfigDefaultFonts = option()
    hinting: FontconfigHinting = option()
    subpixel_lcdfilter: str = option("subpixel.lcdfilter", nix_default="default")
    subpixel_rgba: str = option("subpixel.rgba", nix_default="none")
    useEmbeddedBitmaps: bool = option(nix_default=True)
