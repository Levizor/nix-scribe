from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.desktopManager.gnome import Gnome

gnome = presence_scanner(
    "services.desktopManager.gnome", Gnome, binaries=("gnome-shell",)
)
