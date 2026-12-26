"""Scan Ananicy / ananicy-cpp auto-nice daemon enablement and configuration.

Checks `ananicy-cpp.service` and `ananicy.service` systemd unit enablement and
reads `/etc/ananicy.d/ananicy.conf`. Always sets `package = pkgs.ananicy-cpp`
and `rulesProvider = pkgs.ananicy-rules-cachyos` because upstream removed
`pkgs.ananicy` from nixpkgs. Parses key-value settings with bool/int coercion
matching NixOS `services.ananicy.settings`.
"""

from functools import partial
from typing import Any

from nix_scribe.export import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.ananicy import Ananicy

ananicy = Scanner("services.ananicy", phase=ScannerPhase.NORMAL)

CONFIG_PATHS = ["/etc/ananicy.d/ananicy.conf"]
ANANICY_UNIT = "ananicy.service"
ANANICY_CPP_UNIT = "ananicy-cpp.service"

BOOL_KEYS = frozenset(
    {
        "cgroup_load",
        "type_load",
        "rule_load",
        "apply_nice",
        "apply_latnice",
        "apply_ioclass",
        "apply_ionice",
        "apply_sched",
        "apply_oom_score_adj",
        "apply_cgroup",
        "check_disks_schedulers",
        "cgroup_realtime_workaround",
        "log_applied_rule",
    }
)
INT_KEYS = frozenset({"check_freq"})


def _coerce_settings(raw: dict[str, Any]) -> dict[str, int | bool | str]:
    settings: dict[str, int | bool | str] = {}
    for key, value in raw.items():
        if not isinstance(value, str):
            settings[key] = value
            continue
        text = value.strip()
        if not text:
            continue

        if key in BOOL_KEYS:
            parsed_bool = parse_bool(text)
            settings[key] = parsed_bool if parsed_bool is not None else text
        elif key in INT_KEYS:
            parsed_int = parse_int(text)
            settings[key] = parsed_int if parsed_int is not None else text
        else:
            settings[key] = text
    return settings


@ananicy.scanner()
def scan(context: SystemContext) -> Ananicy | None:
    cpp_enabled = context.systemctl.is_enabled(ANANICY_CPP_UNIT)
    legacy_enabled = context.systemctl.is_enabled(ANANICY_UNIT)
    if not cpp_enabled and not legacy_enabled:
        return None

    # pkgs.ananicy was removed from nixpkgs; both package and rulesProvider must be set
    # explicitly or evaluation throws on the removed default package.
    mod = Ananicy(
        enable=True,
        package=nix_raw("pkgs.ananicy-cpp"),
        rulesProvider=nix_raw("pkgs.ananicy-rules-cachyos"),
    )

    reader = ConfigReader(
        context,
        partial(parse_kv, strip_inline_comments=True),
        normalize=False,
    )
    raw_config = reader.read_merge_configs_from_paths_list(CONFIG_PATHS)
    settings = _coerce_settings(raw_config)
    if settings:
        mod.settings = settings

    return mod
