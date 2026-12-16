"""Scan for Wayfire compositor installations via binary or Wayland session entry.

Checks /usr/bin/wayfire (Arch, Fedora) and /usr/share/wayland-sessions/wayfire.desktop.
Omits plugins and xwayland overrides because Wayfire configuration is user-scoped.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.wayfire import Wayfire

wayfire = Scanner("programs.wayfire")

SESSION_PATHS = ["/usr/share/wayland-sessions/wayfire.desktop"]


@wayfire.scanner()
def scan(context: SystemContext) -> Wayfire | None:
    if not context.find_executable_path("wayfire") and not any(
        context.path_exists(p) for p in SESSION_PATHS
    ):
        return None

    return Wayfire(enable=True)
