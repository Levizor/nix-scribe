"""Scan for labwc compositor installations via binary or Wayland session entry.

Checks /usr/bin/labwc (Arch, Fedora, Ubuntu) and the Wayland session desktop file.
Ignores /etc/xdg/labwc example configs alone to avoid unpurged conffile false positives.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.labwc import Labwc

labwc = presence_scanner(
    "programs.labwc",
    Labwc,
    binaries=("labwc",),
    files=("/usr/share/wayland-sessions/labwc.desktop",),
)
