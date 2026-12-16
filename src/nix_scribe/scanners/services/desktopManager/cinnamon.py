"""Scan for the Cinnamon desktop environment.

Checks for `cinnamon-session` (shipped in `cinnamon-session` across Ubuntu, Fedora,
and Arch). Targets `services.desktopManager.cinnamon` rather than the deprecated
`services.xserver.desktopManager.cinnamon` alias; Xorg is handled by `services.xserver`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.desktopManager.cinnamon import Cinnamon

cinnamon = Scanner("services.desktopManager.cinnamon", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "cinnamon-session"


@cinnamon.scanner()
def scan(context: SystemContext) -> Cinnamon | None:
    if not context.find_executable_path(SESSION_BINARY):
        return None
    return Cinnamon(enable=True)
