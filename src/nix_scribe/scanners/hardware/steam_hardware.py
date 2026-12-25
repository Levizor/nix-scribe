"""Scan Steam hardware udev rules from Valve's `steam-devices` package.

Checks standard udev rule directories (`/etc/udev/rules.d`,
`/usr/lib/udev/rules.d`, `/lib/udev/rules.d`) for `60-steam-input.rules` and
`60-steam-vr.rules`, respecting systemd-style `/etc` shadowing and `/dev/null`
masks. Enabling `hardware.steam-hardware` in NixOS adds
`pkgs.steam-devices-udev-rules` and loads the `uinput` kernel module.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import collect_shadowed_files
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.hardware.steam_hardware import SteamHardware

steam_hardware = Scanner("hardware.steam-hardware", phase=ScannerPhase.NORMAL)

# Precedence matches systemd-udevd: /etc overrides vendor /usr/lib and /lib rules.
UDEV_RULES_DIRS = [
    "/etc/udev/rules.d",
    "/usr/lib/udev/rules.d",
    "/lib/udev/rules.d",
]

STEAM_UDEV_RULES = frozenset(
    {
        "60-steam-input.rules",
        "60-steam-vr.rules",
    }
)


@steam_hardware.scanner()
def scan(context: SystemContext) -> SteamHardware | None:
    files = collect_shadowed_files(context, UDEV_RULES_DIRS, suffix=".rules")
    if any(posixpath.basename(path) in STEAM_UDEV_RULES for path in files):
        return SteamHardware(enable=True)
    return None
