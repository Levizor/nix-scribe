"""Scan for Wayfire compositor installations via binary or Wayland session entry.

Checks /usr/bin/wayfire (Arch, Fedora) and /usr/share/wayland-sessions/wayfire.desktop.
Omits plugins and xwayland overrides because Wayfire configuration is user-scoped.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.wayfire import Wayfire

wayfire = presence_scanner(
    "programs.wayfire",
    Wayfire,
    binaries=("wayfire",),
    files=("/usr/share/wayland-sessions/wayfire.desktop",),
)
