"""Scan fprintd presence via `fprintd.service`.

Checks unit presence rather than `is_enabled` because `fprintd.service` is a static
D-Bus-activated unit on Ubuntu, Fedora, and Arch. `/etc/fprintd.conf` only configures
`[storage]` and is ignored because NixOS `services.fprintd` exposes no settings option.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fprintd import Fprintd

fprintd = Scanner("services.fprintd", phase=ScannerPhase.NORMAL)

FPRINTD_UNIT = "fprintd.service"


@fprintd.scanner()
def scan(context: SystemContext) -> Fprintd | None:
    if not context.systemctl.exists(FPRINTD_UNIT):
        return None

    return Fprintd(enable=True)
