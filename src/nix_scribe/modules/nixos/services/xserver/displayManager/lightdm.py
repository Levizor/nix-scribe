from nix_scribe.lib.nix_module import NixModule, option


class LightdmGreetersGtkCursorTheme(NixModule):
    name: str = option(nix_default="Adwaita")
    size: int = option(nix_default=16)


class LightdmGreetersGtk(NixModule):
    enable: bool = option(nix_default=True)
    theme_name: str = option("theme.name", nix_default="Adwaita")
    iconTheme_name: str = option("iconTheme.name", nix_default="Adwaita")
    cursorTheme: LightdmGreetersGtkCursorTheme = option()
    clock_format: str = option("clock-format")
    indicators: list[str] = option()


class LightdmGreetersSlickCursorTheme(NixModule):
    name: str = option(nix_default="Adwaita")
    size: int = option(nix_default=24)


class LightdmGreetersSlick(NixModule):
    enable: bool = option(nix_default=False)
    theme_name: str = option("theme.name", nix_default="Adwaita")
    iconTheme_name: str = option("iconTheme.name", nix_default="Adwaita")
    font_name: str = option("font.name", nix_default="Ubuntu 11")
    cursorTheme: LightdmGreetersSlickCursorTheme = option()
    draw_user_backgrounds: bool = option("draw-user-backgrounds", nix_default=False)


class LightdmGreetersMini(NixModule):
    enable: bool = option(nix_default=False)
    user: str = option(nix_default="root")


class LightdmGreeters(NixModule):
    gtk: LightdmGreetersGtk = option()
    slick: LightdmGreetersSlick = option()
    mini: LightdmGreetersMini = option()


class Lightdm(
    NixModule,
    prefix="services.xserver.displayManager.lightdm",
    claims={"lightdm"},
):
    """LightDM display manager NixOS configuration."""

    enable: bool = option(nix_default=False)
    autoLogin_timeout: int = option("autoLogin.timeout", nix_default=0)
    background: str = option()
    greeters: LightdmGreeters = option()
