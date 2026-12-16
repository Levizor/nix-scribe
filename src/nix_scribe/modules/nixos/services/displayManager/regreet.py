from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class RegreetFont(NixModule):
    name: str = option(nix_default="Cantarell")
    size: int = option(nix_default=16)


class Regreet(
    NixModule,
    prefix="services.displayManager.regreet",
    claims={"regreet"},
):
    """ReGreet GTK4 greeter for greetd."""

    enable: bool = option(nix_default=False)
    cageArgs: list[str] = option(nix_default=["-s", "-d"])
    theme_name: str = option("theme.name", nix_default="Adwaita")
    iconTheme_name: str = option("iconTheme.name", nix_default="Adwaita")
    cursorTheme_name: str = option("cursorTheme.name", nix_default="Adwaita")
    font: RegreetFont = option()
    extraCss: str = option(nix_default="")
    settings: dict[str, Any] = option()
