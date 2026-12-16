"""Scan for the Xfce desktop environment.

Checks for `xfce4-session` (shipped in `xfce4-session` across Ubuntu, Fedora, and
Arch). Xorg server enablement is handled independently by `services.xserver`; NixOS
composition knobs (`noDesktop`, `enableXfwm`, `enableScreensaver`) stay at defaults.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.desktopManager.xfce import Xfce

xfce = Scanner("services.xserver.desktopManager.xfce", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "xfce4-session"


@xfce.scanner()
def scan(context: SystemContext) -> Xfce | None:
    if not context.find_executable_path(SESSION_BINARY):
        return None
    return Xfce(enable=True)
