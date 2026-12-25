"""Scan colord color management daemon presence.

Checks `colord.service` presence across Ubuntu, Fedora, and Arch. colord has no
`/etc` configuration files and its unit is static/D-Bus-activated rather than
enabled via `.wants` symlinks, so presence (unless masked) maps to `enable = true`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.colord import Colord

colord = Scanner("services.colord", phase=ScannerPhase.NORMAL)

COLORD_UNIT = "colord.service"


@colord.scanner()
def scan(context: SystemContext) -> Colord | None:
    if not context.systemctl.exists(COLORD_UNIT):
        return None

    return Colord(enable=True)
