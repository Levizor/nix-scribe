"""Scan persistent kernel sysctl parameters from `/etc/sysctl.conf` and `/etc/sysctl.d`.

Coerces canonical integer strings to ints for NixOS `boot.kernel.sysctl` and omits
truthy IPv6-disable keys that are owned by `networking.enableIPv6`.
"""

import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import is_truthy
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.sysctl import parse_sysctl
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.boot.sysctl import Sysctl

sysctl = Scanner("boot.sysctl")

SYSCTL_PATHS = [
    "/etc/sysctl.conf",
    "/etc/sysctl.d",
]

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
def scan(context: SystemContext) -> Sysctl | None:
    reader = ConfigReader(context, parse_sysctl, normalize=False, suffix=".conf")
    raw_config = reader.read_merge_configs_from_paths_list(SYSCTL_PATHS)

    settings: dict[str, int | str] = {}
    for key, value in raw_config.items():
        # Skip truthy IPv6 disable keys: the networking scanner maps them to
        # networking.enableIPv6 = false, which already sets these sysctl keys
        # in NixOS (emitting them here would duplicate or conflict with it).
        if key in IPV6_DISABLE_KEYS and is_truthy(value):
            continue
        settings[key] = _coerce_sysctl_value(value)

    if not settings:
        return None

    return Sysctl(sysctl=settings)
