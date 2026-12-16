from nix_scribe.lib.nix_module import NixModule, option

CINNAMON_PACKAGES: set[str] = {
    # Core shell, session, and file manager
    "cinnamon",
    "cinnamon-session",
    "cinnamon-desktop",
    "cinnamon-menus",
    "cinnamon-translations",
    "cinnamon-screensaver",
    "cinnamon-control-center",
    "cinnamon-settings-daemon",
    "muffin",
    "nemo",
    "nemo-with-extensions",
    "xapp",
    # Default apps (services.cinnamon.apps.enable defaults to true)
    "bulky",
    "warpinator",
    "clockenstein",
    "xepub",
    "xviewer",
    "xreader",
    "xed-editor",
    "pix",
    "superlight",
    "unfold",
    "celluloid",
    "gnome-calculator",
    "gucharmap",
    "velocitty",
    "gnome-disk-utility",
    # Themes, services, and portals
    "adwaita-icon-theme",
    "gnome-themes-extra",
    "mint-artwork",
    "mint-cursor-themes",
    "mint-l-icons",
    "mint-l-theme",
    "mint-themes",
    "mint-x-icons",
    "mint-y-icons",
    "xapp-symbolic-icons",
    "gnome-online-accounts-gtk",
    "gnome-keyring",
    "networkmanagerapplet",
    "xdg-desktop-portal-xapp",
    "xdg-desktop-portal-gtk",
}


class Cinnamon(
    NixModule,
    prefix="services.desktopManager.cinnamon",
    claims=CINNAMON_PACKAGES,
):
    """Cinnamon desktop environment"""

    enable: bool = option(nix_default=False)
