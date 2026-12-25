"""Scan irqbalance daemon enablement from systemd `irqbalance.service`.

Ubuntu, Fedora, and Arch all ship `irqbalance.service`. NixOS `services.irqbalance`
only exposes `enable` and `package`, so distro environment files
(`/etc/default/irqbalance` on Ubuntu, `/etc/sysconfig/irqbalance` on Fedora) have no
corresponding module options and are intentionally omitted.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.irqbalance import Irqbalance

irqbalance = Scanner("services.irqbalance", phase=ScannerPhase.NORMAL)

IRQBALANCE_UNIT = "irqbalance.service"


@irqbalance.scanner()
def scan(context: SystemContext) -> Irqbalance | None:
    if not context.systemctl.is_enabled(IRQBALANCE_UNIT):
        return None

    return Irqbalance(enable=True)
