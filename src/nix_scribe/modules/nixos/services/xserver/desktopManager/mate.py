from nix_scribe.lib.nix_module import NixModule, option

MATE_PACKAGES: set[str] = {
    # Core session, window manager, panel, and file manager
    "libmatekbd",
    "libmatemixer",
    "libmateweather",
    "marco",
    "mate-common",
    "mate-control-center",
    "mate-desktop",
    "mate-icon-theme",
    "mate-menus",
    "mate-notification-daemon",
    "mate-polkit",
    "mate-session-manager",
    "mate-settings-daemon",
    "mate-themes",
    "caja",
    "caja-with-extensions",
    "mate-panel",
    "mate-panel-with-applets",
    # Default apps and utilities
    "atril",
    "caja-extensions",
    "engrampa",
    "eom",
    "mate-applets",
    "mate-backgrounds",
    "mate-calc",
    "mate-indicator-applet",
    "mate-media",
    "mate-netbook",
    "mate-power-manager",
    "mate-screensaver",
    "mate-system-monitor",
    "mate-terminal",
    "mate-user-guide",
    "mate-utils",
    "mozo",
    "pluma",
    "yelp",
    "gnome-keyring",
}


class Mate(
    NixModule,
    prefix="services.xserver.desktopManager.mate",
    claims=MATE_PACKAGES,
):
    """MATE desktop environment"""

    enable: bool = option(nix_default=False)
    enableWaylandSession: bool = option(
        nix_default=False, claims={"mate-wayland-session"}
    )
