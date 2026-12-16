"""Scan for the MATE desktop environment.

Checks for `mate-session` (shipped in `mate-session-manager` across Ubuntu, Fedora,
and Arch). Xorg server enablement is handled independently by `services.xserver`;
extension and applet package lists stay at NixOS defaults.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.desktopManager.mate import Mate

mate = Scanner("services.xserver.desktopManager.mate", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "mate-session"


@mate.scanner()
def scan(context: SystemContext) -> Mate | None:
    if not context.find_executable_path(SESSION_BINARY):
        return None
    return Mate(enable=True)
