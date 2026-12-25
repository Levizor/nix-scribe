"""Scan ratbagd presence via `ratbagd.service`.

Checks unit presence rather than `is_enabled` because ratbagd is D-Bus activated
(`dbus-org.freedesktop.ratbag1.service`) across Ubuntu, Fedora, and Arch. Yields
when the unit is masked.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.ratbagd import Ratbagd

ratbagd = Scanner("services.ratbagd", phase=ScannerPhase.NORMAL)

RATBAGD_UNIT = "ratbagd.service"


@ratbagd.scanner()
def scan(context: SystemContext) -> Ratbagd | None:
    # ratbagd.service is D-Bus activated across distros, so check presence rather than is_enabled.
    if not context.systemctl.exists(RATBAGD_UNIT):
        return None

    return Ratbagd(enable=True)
