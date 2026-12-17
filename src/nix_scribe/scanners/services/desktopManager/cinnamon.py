"""Scan for the Cinnamon desktop environment.

Checks for `cinnamon-session` (shipped in `cinnamon-session` across Ubuntu, Fedora,
and Arch) and Mint XApps binaries for `services.cinnamon.apps.enable`. Targets
`services.desktopManager.cinnamon` rather than the deprecated
`services.xserver.desktopManager.cinnamon` alias; Xorg is handled by `services.xserver`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.desktopManager.cinnamon import (
    CINNAMON_APPS_PACKAGES,
    Cinnamon,
)

cinnamon = Scanner("services.desktopManager.cinnamon", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "cinnamon-session"
MINT_XAPP_BINARIES = (
    "xed",
    "xviewer",
    "xreader",
    "pix",
    "bulky",
    "warpinator",
    "clockenstein",
    "xepub",
    "superlight",
    "unfold",
)


@cinnamon.scanner()
def scan(context: SystemContext) -> Cinnamon | None:
    if not context.find_executable_path(SESSION_BINARY):
        return None

    mod = Cinnamon(enable=True)
    if any(context.find_executable_path(binary) for binary in MINT_XAPP_BINARIES):
        mod.apps_enable = True
        # Claim dynamically so apps_enable=False does not suppress standalone Mint/GNOME apps.
        mod.claim(*CINNAMON_APPS_PACKAGES)
    else:
        # Override cinnamon.nix's mkDefault true when Cinnamon is installed without Mint apps.
        mod.apps_enable = False

    return mod
