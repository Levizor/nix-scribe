from nix_scribe.lib.nix_module import NixModule, option


class MullvadVpn(NixModule, prefix="services.mullvad-vpn", claims={"mullvad"}):
    """Mullvad VPN daemon and optional desktop GUI."""

    enable: bool = option(nix_default=False)
    enableEarlyBootBlocking: bool = option(nix_default=False)
    enableExcludeWrapper: bool = option(nix_default=True)
    gui_enable: bool = option("gui.enable", nix_default=False)
