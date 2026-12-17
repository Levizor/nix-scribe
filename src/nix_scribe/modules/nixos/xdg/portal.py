from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class XdgPortal(
    NixModule,
    prefix="xdg.portal",
    claims={"xdg-desktop-portal", "xdg-utils"},
):
    """XDG desktop portal NixOS configuration."""

    enable: bool = option(nix_default=False)
    config: dict[str, dict[str, list[str]]] = option()
    extraPortals: list[Any] = option(arguments={"pkgs"})
    wlr_enable: bool = option(
        "wlr.enable", claims={"xdg-desktop-portal-wlr"}, nix_default=False
    )
    wlr_settings: dict[str, Any] = option("wlr.settings")
    lxqt_enable: bool = option(
        "lxqt.enable", claims={"lxqt.xdg-desktop-portal-lxqt"}, nix_default=False
    )
