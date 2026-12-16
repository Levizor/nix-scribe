from nix_scribe.lib.nix_module import NixModule, option


class XserverXkb(NixModule):
    """X11 keyboard (XKB) configuration."""

    layout: str = option(nix_default="us")
    variant: str = option(nix_default="")
    model: str = option(nix_default="pc104")
    options: str = option(nix_default="terminate:ctrl_alt_bksp")


class Xserver(NixModule, prefix="services.xserver"):
    """X.Org X11 server configuration."""

    enable: bool = option(claims={"xorg-server"}, nix_default=False)
    xkb: XserverXkb = option()
    dpi: int = option()
    autoRepeatDelay: int = option()
    autoRepeatInterval: int = option()
    enableTCP: bool = option(nix_default=False)
    enableCtrlAltBackspace: bool = option(nix_default=False)
    enableTearFree: bool = option(nix_default=False)
    defaultDepth: int = option(nix_default=0)
