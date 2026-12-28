"""Scan for Niri compositor installations via binary or Wayland session entry.

Checks /usr/bin/niri (Arch, Fedora) and /usr/share/wayland-sessions/niri.desktop.
Omits useNautilus because portal file-chooser wiring is NixOS-specific plumbing.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.niri import Niri

niri = presence_scanner(
    "programs.niri",
    Niri,
    binaries=("niri",),
    files=("/usr/share/wayland-sessions/niri.desktop",),
)
