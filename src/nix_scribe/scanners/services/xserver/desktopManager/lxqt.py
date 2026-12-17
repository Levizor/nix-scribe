"""Scan for the LXQt desktop environment.

Checks for `lxqt-session` or `startlxqt`. Ubuntu and Arch ship both binaries in
`lxqt-session`, while Fedora splits `startlxqt` into `lxqt-x11-session`. Xorg
server enablement is handled independently by `services.xserver`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.desktopManager.lxqt import Lxqt

lxqt = Scanner("services.xserver.desktopManager.lxqt", phase=ScannerPhase.NORMAL)

SESSION_BINARIES = ("lxqt-session", "startlxqt")


@lxqt.scanner()
def scan(context: SystemContext) -> Lxqt | None:
    if not any(context.find_executable_path(binary) for binary in SESSION_BINARIES):
        return None
    return Lxqt(enable=True)
