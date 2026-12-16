"""Scan for Niri compositor installations via binary or Wayland session entry.

Checks /usr/bin/niri (Arch, Fedora) and /usr/share/wayland-sessions/niri.desktop.
Omits useNautilus because portal file-chooser wiring is NixOS-specific plumbing.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.niri import Niri

niri = Scanner("programs.niri")

SESSION_PATHS = ["/usr/share/wayland-sessions/niri.desktop"]


@niri.scanner()
def scan(context: SystemContext) -> Niri | None:
    if not context.find_executable_path("niri") and not any(
        context.path_exists(p) for p in SESSION_PATHS
    ):
        return None

    return Niri(enable=True)
