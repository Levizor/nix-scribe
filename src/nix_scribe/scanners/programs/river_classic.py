"""Scan for River compositor installations via binary or Wayland session entry.

Checks /usr/bin/river (Arch, Fedora) and /usr/share/wayland-sessions/river.desktop.
Targets programs.river-classic, the active non-deprecated NixOS option prefix after
upstream renamed programs.river.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.river_classic import RiverClassic

river_classic = Scanner("programs.river-classic")

SESSION_PATHS = ["/usr/share/wayland-sessions/river.desktop"]


@river_classic.scanner()
def scan(context: SystemContext) -> RiverClassic | None:
    if not context.find_executable_path("river") and not any(
        context.path_exists(p) for p in SESSION_PATHS
    ):
        return None

    return RiverClassic(enable=True)
