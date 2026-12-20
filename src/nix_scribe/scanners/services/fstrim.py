"""Scan periodic SSD TRIM timer state and schedule from systemd `fstrim.timer`.

Checks `fstrim.timer` enablement across Ubuntu, Fedora, and Arch and reads `OnCalendar=`
from shadowed unit files and `fstrim.timer.d/*.conf` drop-ins. Leaves `util-linux`
unclaimed because NixOS `services.fstrim` only adds it to `systemd.packages`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fstrim import Fstrim

fstrim = Scanner("services.fstrim", phase=ScannerPhase.NORMAL)

FSTRIM_TIMER_UNIT = "fstrim.timer"


@fstrim.scanner()
def scan(context: SystemContext) -> Fstrim | None:
    # NixOS defaults services.fstrim.enable to true; emit false only when explicitly masked.
    if context.systemctl.is_masked(FSTRIM_TIMER_UNIT):
        return Fstrim(enable=False)

    if not context.systemctl.is_enabled(FSTRIM_TIMER_UNIT):
        return None

    mod = Fstrim(enable=True)

    unit = context.systemctl.read_unit(FSTRIM_TIMER_UNIT)
    if unit is not None:
        on_calendar = unit.get("Timer", "OnCalendar")
        if on_calendar:
            mod.interval = on_calendar

    return mod
