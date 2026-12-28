"""Scan irqbalance daemon enablement from systemd `irqbalance.service`.

Ubuntu, Fedora, and Arch all ship `irqbalance.service`. NixOS `services.irqbalance`
only exposes `enable` and `package`, so distro environment files
(`/etc/default/irqbalance` on Ubuntu, `/etc/sysconfig/irqbalance` on Fedora) have no
corresponding module options and are intentionally omitted.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.irqbalance import Irqbalance

irqbalance = presence_scanner(
    "services.irqbalance",
    Irqbalance,
    units=("irqbalance.service",),
)
