"""Scan `systemd-timesyncd` service state and NTP configuration.

Checks `systemd-timesyncd.service` (alias `dbus-org.freedesktop.timesync1.service`)
and reads `/etc/systemd/timesyncd.conf` with `/etc/systemd/timesyncd.conf.d/*.conf`
drop-ins. Because NixOS defaults `services.timesyncd.enable` to `!config.boot.isContainer`,
only `enable = false` is emitted when disabled or masked; `enable = true` is omitted
so it does not conflict with `qemu-vm.nix` (`services.timesyncd.enable = false;`)
when building a VM.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.timesyncd import Timesyncd

timesyncd = Scanner("services.timesyncd", phase=ScannerPhase.NORMAL)

UNIT_NAME = "systemd-timesyncd.service"
TIMESYNCD_PATHS = [
    "/etc/systemd/timesyncd.conf",
    "/etc/systemd/timesyncd.conf.d",
]


@timesyncd.scanner()
def scan(context: SystemContext) -> Timesyncd | None:
    # NixOS defaults services.timesyncd.enable to true outside containers; emit false when disabled or masked.
    if context.systemctl.is_masked(UNIT_NAME) or context.systemctl.is_disabled(
        UNIT_NAME
    ):
        return Timesyncd(enable=False)

    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    # Omit enable = true: NixOS already enables timesyncd outside containers, and an
    # explicit `true` conflicts with qemu-vm.nix's unconditional `enable = false`.
    mod = Timesyncd()

    reader = ConfigReader(context, parse_ini, suffix=".conf", normalize=True)
    config = reader.read_merge_configs_from_paths_list(TIMESYNCD_PATHS)

    raw_time = config.get("Time")
    if not isinstance(raw_time, dict) or not raw_time:
        return None

    settings: dict[str, Any] = {}
    for key, value in raw_time.items():
        if key == "NTP":
            items = str(value).split()
            if items:
                mod.servers = items
            else:
                # emitter.py drops empty lists; set settings.Time.NTP = "" so NixOS writes `NTP=`.
                settings[key] = ""
        elif key == "FallbackNTP":
            items = str(value).split()
            if items:
                mod.fallbackServers = items
            else:
                settings[key] = ""
        else:
            settings[key] = value

    if settings:
        mod.settings_Time = settings

    return mod
