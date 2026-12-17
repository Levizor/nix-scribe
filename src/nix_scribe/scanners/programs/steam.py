"""Scan for Steam and optional Protontricks installations.

Detects /usr/bin/steam (Arch, Fedora, Valve .deb), /usr/games/steam (Ubuntu
steam-installer), and /usr/share/applications/steam.desktop, plus optional
/usr/bin/protontricks. NixOS automatically enables 32-bit graphics and
hardware.steam-hardware; pkgs.steam is unfree so users need allowUnfree.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.steam import Steam

steam = Scanner("programs.steam")

# Ubuntu's steam-installer places the wrapper in /usr/games/steam, which is not
# in SystemContext's default binary search paths.
STEAM_PATHS = [
    "/usr/games/steam",
    "/usr/share/applications/steam.desktop",
]


@steam.scanner()
def scan(context: SystemContext) -> Steam | None:
    if not context.find_executable_path("steam") and not any(
        context.path_exists(p) for p in STEAM_PATHS
    ):
        return None

    mod = Steam(enable=True)
    if context.find_executable_path("protontricks"):
        mod.protontricks_enable = True

    return mod
