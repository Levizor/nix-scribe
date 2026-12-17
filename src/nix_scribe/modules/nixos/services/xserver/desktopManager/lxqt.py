from nix_scribe.lib.nix_module import NixModule, option

LXQT_PACKAGES: set[str] = {
    # Prerequisites and default icon theme
    "openbox",
    "kdePackages.kwindowsystem",
    "kdePackages.libkscreen",
    "kdePackages.qtsvg",
    "kdePackages.breeze-icons",
    # Core LXQt packages
    "lxqt.libqtxdg",
    "lxqt.libsysstat",
    "lxqt.liblxqt",
    "lxqt.qtxdg-tools",
    "lxqt.libdbusmenu-lxqt",
    "lxqt.libfm-qt",
    "lxqt.lxqt-about",
    "lxqt.lxqt-admin",
    "lxqt.lxqt-config",
    "lxqt.lxqt-globalkeys",
    "lxqt.lxqt-menu-data",
    "lxqt.lxqt-notificationd",
    "lxqt.lxqt-openssh-askpass",
    "lxqt.lxqt-policykit",
    "lxqt.lxqt-powermanagement",
    "lxqt.lxqt-qtplugin",
    "lxqt.lxqt-session",
    "lxqt.lxqt-sudo",
    "lxqt.lxqt-themes",
    "lxqt.lxqt-wayland-session",
    "lxqt.pavucontrol-qt",
    "lxqt.lxqt-panel",
    "lxqt.lxqt-runner",
    "lxqt.pcmanfm-qt",
    "pcmanfm-qt",
    # Optional default apps and portal
    "lxqt.qterminal",
    "lxqt.obconf-qt",
    "lxqt.lximage-qt",
    "lxqt.lxqt-archiver",
    "lxqt.qps",
    "lxqt.screengrab",
    "xscreensaver",
    "lxqt.xdg-desktop-portal-lxqt",
}


class Lxqt(
    NixModule,
    prefix="services.xserver.desktopManager.lxqt",
    claims=LXQT_PACKAGES,
):
    """LXQt desktop environment"""

    enable: bool = option(nix_default=False)
