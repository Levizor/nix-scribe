"""Scan blueman presence via `blueman-mechanism.service` and `blueman-manager`.

Checks unit existence rather than `is_enabled` because `blueman-mechanism.service` is
D-Bus activated across Ubuntu (`/lib/systemd/system`), Fedora, and Arch
(`/usr/lib/systemd/system`). Also falls back to the `blueman-manager` binary. Yields
when `blueman-mechanism.service` is masked.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.blueman import Blueman

blueman = Scanner("services.blueman", phase=ScannerPhase.NORMAL)

BLUEMAN_UNIT = "blueman-mechanism.service"
BLUEMAN_BINARY = "blueman-manager"


@blueman.scanner()
def scan(context: SystemContext) -> Blueman | None:
    if context.systemctl.is_masked(BLUEMAN_UNIT):
        return None

    has_unit = context.systemctl.exists(BLUEMAN_UNIT)
    has_binary = context.find_executable_path(BLUEMAN_BINARY) is not None
    if not has_unit and not has_binary:
        return None

    return Blueman(enable=True)
