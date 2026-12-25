"""Scan `smartd` (smartmontools) service state and `smartd.conf` settings.

Checks `smartd.service` (Arch/Fedora/Ubuntu) and `smartmontools.service` (Ubuntu alias),
then reads `/etc/smartd.conf` (Arch/Ubuntu) or `/etc/smartmontools/smartd.conf` (Fedora).
Distro `-m`/`-M exec` mail directives are stripped because NixOS manages notifications
via `services.smartd.notifications.*` and distro helper paths do not exist on NixOS.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.smartd import (
    parse_smartd_conf,
    strip_smartd_mail_options,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.smartd import Smartd

smartd = Scanner("services.smartd", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["smartd.service", "smartmontools.service"]
CONFIG_PATHS = [
    "/etc/smartd.conf",
    "/etc/smartmontools/smartd.conf",
]


def _read_first_config(context: SystemContext) -> str | None:
    for path in CONFIG_PATHS:
        if context.is_file(path):
            content = context.read_file(path)
            if content is not None:
                return content
    return None


@smartd.scanner()
def scan(context: SystemContext) -> Smartd | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    mod = Smartd(enable=True)
    content = _read_first_config(context)
    if content is None:
        return mod

    parsed = parse_smartd_conf(content)

    default_tokens = parsed.get("default")
    if default_tokens is not None:
        cleaned_default = strip_smartd_mail_options(default_tokens)
        if cleaned_default:
            mod.defaults_monitored = " ".join(cleaned_default)

    devices: list[dict[str, str]] = []
    for entry in parsed.get("devices", []):
        device_entry: dict[str, str] = {"device": entry["device"]}
        cleaned_opts = strip_smartd_mail_options(entry.get("options", []))
        if cleaned_opts:
            device_entry["options"] = " ".join(cleaned_opts)
        devices.append(device_entry)

    if devices:
        mod.devices = devices

    devicescan_tokens = parsed.get("devicescan")
    if devicescan_tokens is not None:
        mod.autodetect = True
        cleaned_scan = strip_smartd_mail_options(devicescan_tokens)
        if cleaned_scan:
            mod.defaults_autodetected = " ".join(cleaned_scan)
    elif devices:
        # Guard NixOS assertion: autodetect = false requires a non-empty devices list.
        mod.autodetect = False

    return mod
