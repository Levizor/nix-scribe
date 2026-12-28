from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.services.desktopManager.plasma6 import Plasma6

plasma6 = presence_scanner(
    "services.desktopManager.plasma6", Plasma6, binaries=("plasmashell",)
)
