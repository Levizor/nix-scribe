from nix_scribe.lib.nix_module import NixModule, option

XFCE_CORE_PACKAGES: set[str] = {
    # Core session and desktop components
    "xfce4-session",
    "xfce4-settings",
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

XFCE_DESKTOP_PACKAGES: set[str] = {"xfce4-panel", "xfdesktop"}
XFCE_XFWM_PACKAGES: set[str] = {"xfwm4", "xfwm4-themes"}
XFCE_SCREENSAVER_PACKAGES: set[str] = {"xfce4-screensaver"}


class Xfce(
    NixModule,
    prefix="services.xserver.desktopManager.xfce",
    claims=XFCE_CORE_PACKAGES,
):
    """Xfce desktop environment"""

    enable: bool = option(nix_default=False)
    noDesktop: bool = option(nix_default=False)
    enableXfwm: bool = option(nix_default=True)
    enableScreensaver: bool = option(nix_default=True)
    enableWaylandSession: bool = option(
        nix_default=False, claims={"xdg-desktop-portal-wlr"}
    )
    waylandSessionCompositor: str = option(nix_default="")
