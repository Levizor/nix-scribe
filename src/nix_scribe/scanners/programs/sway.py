"""Scan for Sway compositor installations via binary or Wayland session entry.

Checks /usr/bin/sway (Arch, Fedora, Ubuntu) and the Wayland session desktop file.
Ignores /etc/sway/config alone to avoid false positives from unpurged distro conffiles;
wrapperFeatures, extraSessionCommands, and extraOptions are NixOS-only plumbing.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.sway import Sway

sway = Scanner("programs.sway")

SESSION_PATHS = ["/usr/share/wayland-sessions/sway.desktop"]


@sway.scanner()
def scan(context: SystemContext) -> Sway | None:
    if not context.find_executable_path("sway") and not any(
        context.path_exists(p) for p in SESSION_PATHS
    ):
        return None

    return Sway(enable=True)
