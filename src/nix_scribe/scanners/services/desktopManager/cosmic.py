from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.services.desktopManager.cosmic import Cosmic

cosmic = presence_scanner(
    "services.desktopManager.cosmic",
    Cosmic,
    binaries=("cosmic-session", "cosmic-comp"),
)
