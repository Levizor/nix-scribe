from nix_scribe.lib.nix_module import NixModule, option

CINNAMON_APPS_PACKAGES: set[str] = {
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
}


class CinnamonApps(NixModule, prefix="services.cinnamon.apps"):
    """Cinnamon default applications"""

    enable: bool = option(nix_default=False)
