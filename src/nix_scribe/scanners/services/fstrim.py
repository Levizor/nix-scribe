"""Scan periodic SSD TRIM timer state and schedule from systemd `fstrim.timer`.

Checks `fstrim.timer` enablement across Ubuntu, Fedora, and Arch and reads `OnCalendar=`
from shadowed unit files and `fstrim.timer.d/*.conf` drop-ins. Leaves `util-linux`
unclaimed because NixOS `services.fstrim` only adds it to `systemd.packages`.
"""

from functools import partial

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fstrim import Fstrim

fstrim = Scanner("services.fstrim", phase=ScannerPhase.NORMAL)

FSTRIM_TIMER_UNIT = "fstrim.timer"
FSTRIM_UNIT_PATHS = [
    "/etc/systemd/system/fstrim.timer",
    "/usr/lib/systemd/system/fstrim.timer",
    "/lib/systemd/system/fstrim.timer",
]
FSTRIM_DROPIN_DIRS = [
    "/etc/systemd/system/fstrim.timer.d",
    "/usr/lib/systemd/system/fstrim.timer.d",
    "/lib/systemd/system/fstrim.timer.d",
]

# Systemd unit files only split key/value on "="; calendar expressions contain ":".
_parse_unit = partial(parse_ini, delimiters=("=",))


@fstrim.scanner()
def scan(context: SystemContext) -> Fstrim | None:
    # NixOS defaults services.fstrim.enable to true; emit false only when explicitly masked.
    if context.systemctl.is_masked(FSTRIM_TIMER_UNIT):
        return Fstrim(enable=False)

    if not context.systemctl.is_enabled(FSTRIM_TIMER_UNIT):
        return None

    mod = Fstrim(enable=True)

    reader = ConfigReader(context, _parse_unit, normalize=False, suffix=".conf")
    parsed = reader.read_shadowed_configs(
        FSTRIM_DROPIN_DIRS, base_files=FSTRIM_UNIT_PATHS
    )
    timer = parsed.get("Timer")
    if isinstance(timer, dict):
        on_calendar = str(timer.get("OnCalendar", "")).strip()
        if on_calendar:
            mod.interval = on_calendar

    return mod
