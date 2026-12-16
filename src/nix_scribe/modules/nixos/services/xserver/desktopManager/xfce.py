from nix_scribe.lib.nix_module import NixModule, option

XFCE_PACKAGES: set[str] = {
    # Core session, window manager, and desktop components
    "xfce4-session",
    "xfce4-settings",
    "xfce4-panel",
    "xfdesktop",
    "xfwm4",
    "xfwm4-themes",
    "xfce4-exo",
    "garcon",
    "libxfce4ui",
    "xfconf",
    "thunar",
    "tumbler",
    "polkit_gnome",
    # Default apps and utilities
    "mousepad",
    "parole",
    "ristretto",
    "xfce4-appfinder",
    "xfce4-notifyd",
    "xfce4-screenshooter",
    "xfce4-screensaver",
    "xfce4-taskmanager",
    "xfce4-terminal",
    "xfce4-power-manager",
    "xfce4-pulseaudio-plugin",
    "pavucontrol",
    # Themes and portals
    "gnome-themes-extra",
    "adwaita-icon-theme",
    "hicolor-icon-theme",
    "tango-icon-theme",
    "xfce4-icon-theme",
    "xdg-desktop-portal-gtk",
    "xdg-desktop-portal-xapp",
}


class Xfce(
    NixModule,
    prefix="services.xserver.desktopManager.xfce",
    claims=XFCE_PACKAGES,
):
    """Xfce desktop environment"""

    enable: bool = option(nix_default=False)
