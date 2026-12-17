"""Scan for Cinnamon default applications (`services.cinnamon.apps`).

Checks whether `cinnamon-session` is present alongside Mint XApps binaries.
`services.desktopManager.cinnamon.enable = true` sets `services.cinnamon.apps.enable`
via `mkDefault true`, so we emit `false` when Cinnamon is installed without Mint apps.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.cinnamon import (
    CINNAMON_APPS_PACKAGES,
    CinnamonApps,
)

cinnamon_apps = Scanner("services.cinnamon.apps", phase=ScannerPhase.NORMAL)

CINNAMON_SESSION_BINARY = "cinnamon-session"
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


@cinnamon_apps.scanner()
def scan(context: SystemContext) -> CinnamonApps | None:
    if not context.find_executable_path(CINNAMON_SESSION_BINARY):
        return None

    if any(context.find_executable_path(binary) for binary in MINT_XAPP_BINARIES):
        mod = CinnamonApps(enable=True)
        # Claim dynamically so enable=False does not suppress standalone Mint/GNOME apps.
        mod.claim(*CINNAMON_APPS_PACKAGES)
        return mod

    return CinnamonApps(enable=False)
