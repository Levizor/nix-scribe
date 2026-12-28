"""Scan for River compositor installations via binary or Wayland session entry.

Checks /usr/bin/river (Arch, Fedora) and /usr/share/wayland-sessions/river.desktop.
Targets programs.river-classic, the active non-deprecated NixOS option prefix after
upstream renamed programs.river.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.river_classic import RiverClassic

river_classic = presence_scanner(
    "programs.river-classic",
    RiverClassic,
    binaries=("river",),
    files=("/usr/share/wayland-sessions/river.desktop",),
)
