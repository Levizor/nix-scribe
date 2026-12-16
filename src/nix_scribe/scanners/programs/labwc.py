"""Scan for labwc compositor installations via binary or Wayland session entry.

Checks /usr/bin/labwc (Arch, Fedora, Ubuntu) and the Wayland session desktop file.
Ignores /etc/xdg/labwc example configs alone to avoid unpurged conffile false positives.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.labwc import Labwc

labwc = Scanner("programs.labwc")

SESSION_PATHS = ["/usr/share/wayland-sessions/labwc.desktop"]


@labwc.scanner()
def scan(context: SystemContext) -> Labwc | None:
    if not context.find_executable_path("labwc") and not any(
        context.path_exists(p) for p in SESSION_PATHS
    ):
        return None

    return Labwc(enable=True)
