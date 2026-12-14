from nix_scribe.lib.nix_module import NixModule, option


class XserverXkb(NixModule):
    """X11 keyboard (XKB) configuration."""

    layout: str = option()
    variant: str = option()
    model: str = option()
    options: str = option()


class Xserver(NixModule, prefix="services.xserver"):
    """X.Org X11 server configuration."""

    enable: bool = option(claims={"xorg-server"})
    xkb: XserverXkb = option()
    dpi: int = option()
    autoRepeatDelay: int = option()
    autoRepeatInterval: int = option()
    enableTCP: bool = option()
    enableCtrlAltBackspace: bool = option()
    enableTearFree: bool = option()
    defaultDepth: int = option()
    deviceSection: str = option()
    monitorSection: str = option()
    serverFlagsSection: str = option()
    inputClassSections: list[str] = option()
