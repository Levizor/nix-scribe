"""Scan for Sway compositor installations via binary or Wayland session entry.

Checks /usr/bin/sway (Arch, Fedora, Ubuntu) and the Wayland session desktop file.
Ignores /etc/sway/config alone to avoid false positives from unpurged distro conffiles;
wrapperFeatures, extraSessionCommands, and extraOptions are NixOS-only plumbing.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.sway import Sway

sway = presence_scanner(
    "programs.sway",
    Sway,
    binaries=("sway",),
    files=("/usr/share/wayland-sessions/sway.desktop",),
)
