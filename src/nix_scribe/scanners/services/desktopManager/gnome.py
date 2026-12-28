from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.services.desktopManager.gnome import Gnome

gnome = presence_scanner(
    "services.desktopManager.gnome", Gnome, binaries=("gnome-shell",)
)
