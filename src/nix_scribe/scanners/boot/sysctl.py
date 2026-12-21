"""Scan persistent kernel sysctl parameters from `/etc/sysctl.conf` and `/etc/sysctl.d`.

Coerces canonical integer strings to ints for NixOS `boot.kernel.sysctl`, skips
host-path or NixOS-conflicting kernel keys, and omits IPv6-disable keys that are
either owned by `networking.enableIPv6` or already at the default `0`.
"""

import re

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.sysctl import parse_sysctl
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.boot.sysctl import Sysctl, SysctlClaim

sysctl = Scanner("boot.sysctl", phase=ScannerPhase.LATE)

SYSCTL_PATHS = [
    "/etc/sysctl.conf",
    "/etc/sysctl.d",
]

# Keys that embed host distro binary paths (breaking coredumps/modprobe/hotplug
# on NixOS) or conflict unconditionally with NixOS definitions (shutdown.nix;
# nixos/modules/tasks/network-interfaces.nix defines use_tempaddr via
# networking.tempAddresses without mkDefault, failing NixOS evaluation).
IGNORED_SYSCTL_KEYS = frozenset(
    {
        "kernel.core_pattern",
        "kernel.poweroff_cmd",
        "kernel.modprobe",
        "kernel.hotplug",
        "net.ipv6.conf.default.use_tempaddr",
    }
)

IPV6_DISABLE_KEYS = frozenset(
    {
        "net.ipv6.conf.all.disable_ipv6",
        "net.ipv6.conf.default.disable_ipv6",
    }
)

_INT_RE = re.compile(r"^(?:0|-?[1-9]\d*)$")


def _coerce_sysctl_value(value: str) -> int | str:
    if _INT_RE.match(value):
        return int(value)
    return value


@sysctl.scanner()
def scan(context: SystemContext, claims: ClaimRegistry | None = None) -> Sysctl | None:
    claimed_keys = (
        {c.key for c in claims.of_type(SysctlClaim)} if claims is not None else set()
    )
    reader = ConfigReader(context, parse_sysctl, normalize=False, suffix=".conf")
    raw_config = reader.read_merge_configs_from_paths_list(SYSCTL_PATHS)

    settings: dict[str, int | str] = {}
    for key, value in raw_config.items():
        if key in IGNORED_SYSCTL_KEYS or key in claimed_keys:
            continue
        # Skip IPv6 disable = 0 since it already matches the NixOS default;
        # truthy values are skipped when networking claims them via SysctlClaim.
        if key in IPV6_DISABLE_KEYS and value.strip() == "0":
            continue
        settings[key] = _coerce_sysctl_value(value)

    if not settings:
        return None

    return Sysctl(sysctl=settings)
