"""Scan snapper subvolume configs and systemd timers.

Reads `/etc/snapper/configs/<name>` (same layout on Ubuntu, Fedora, and Arch)
plus `snapper-timeline.timer`, `snapper-cleanup.timer`, and `snapper-boot.timer`.
Omits `services.snapper.filters` because distros do not ship a default filter file,
and returns `None` when no valid configs exist because NixOS guards the module on
`cfg.configs != { }`.
"""

import posixpath
import re
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int, parse_number
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.snapper import Snapper

snapper = Scanner("services.snapper", phase=ScannerPhase.NORMAL)

CONFIGS_DIR = "/etc/snapper/configs"
TIMELINE_TIMER_UNIT = "snapper-timeline.timer"
CLEANUP_TIMER_UNIT = "snapper-cleanup.timer"
BOOT_TIMER_UNIT = "snapper-boot.timer"

VALID_FSTYPES = frozenset({"btrfs", "bcachefs"})
LIST_KEYS = frozenset({"ALLOW_USERS", "ALLOW_GROUPS"})
BOOL_KEYS = frozenset({"TIMELINE_CREATE", "TIMELINE_CLEANUP"})
TIMELINE_LIMIT_KEYS = frozenset(
    {
        "TIMELINE_LIMIT_HOURLY",
        "TIMELINE_LIMIT_DAILY",
        "TIMELINE_LIMIT_WEEKLY",
        "TIMELINE_LIMIT_MONTHLY",
        "TIMELINE_LIMIT_QUARTERLY",
        "TIMELINE_LIMIT_YEARLY",
    }
)
# NixOS assertions reject these renamed/removed keys.
FORBIDDEN_KEYS = frozenset({"extraConfig", "fstype", "subvolume"})
RANGE_RE = re.compile(r"^\d+(?:-\d+)?$")


def _parse_entry(raw: dict[str, Any]) -> dict[str, Any] | None:
    subvolume = raw.get("SUBVOLUME")
    if not isinstance(subvolume, str) or not subvolume.startswith("/"):
        return None

    fstype = raw.get("FSTYPE")
    if isinstance(fstype, str) and fstype and fstype not in VALID_FSTYPES:
        # NixOS FSTYPE enum only allows btrfs and bcachefs.
        return None

    entry: dict[str, Any] = {"SUBVOLUME": subvolume}
    if isinstance(fstype, str) and fstype:
        entry["FSTYPE"] = fstype

    for key, value in raw.items():
        if key in ("SUBVOLUME", "FSTYPE") or key in FORBIDDEN_KEYS:
            continue
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text:
            continue

        if key in LIST_KEYS:
            items = text.split()
            if items:
                entry[key] = items
        elif key in BOOL_KEYS:
            parsed_bool = parse_bool(text)
            if parsed_bool is not None:
                entry[key] = parsed_bool
        elif key in TIMELINE_LIMIT_KEYS:
            parsed_int = parse_int(text, minimum=0)
            if parsed_int is not None:
                entry[key] = parsed_int
            elif RANGE_RE.match(text):
                entry[key] = text
        else:
            # Parse numbers before bools so "0"/"1" (e.g. NUMBER_LIMIT) stay ints.
            parsed_num = parse_number(text, coerce_int=True)
            if parsed_num is not None:
                entry[key] = parsed_num
                continue
            parsed_bool = parse_bool(text)
            if parsed_bool is not None:
                entry[key] = parsed_bool
            else:
                entry[key] = text

    return entry


@snapper.scanner()
def scan(context: SystemContext) -> Snapper | None:
    reader = ConfigReader(context, parse_kv, normalize=False)
    configs: dict[str, dict[str, Any]] = {}

    for path in context.list_files(CONFIGS_DIR):
        name = posixpath.basename(path)
        raw = reader.read_config(path)
        if not raw:
            continue
        entry = _parse_entry(raw)
        if entry is not None:
            configs[name] = entry

    if not configs:
        return None

    mod = Snapper(configs=configs)

    timeline_unit = context.systemctl.read_unit(TIMELINE_TIMER_UNIT)
    if timeline_unit is not None:
        on_calendar = timeline_unit.get("Timer", "OnCalendar")
        if on_calendar:
            mod.snapshotInterval = on_calendar
        persistent = parse_bool(timeline_unit.get("Timer", "Persistent"))
        if persistent is not None:
            mod.persistentTimer = persistent

    cleanup_unit = context.systemctl.read_unit(CLEANUP_TIMER_UNIT)
    if cleanup_unit is not None:
        on_unit_active = cleanup_unit.get("Timer", "OnUnitActiveSec")
        if on_unit_active:
            mod.cleanupInterval = on_unit_active

    if context.systemctl.is_enabled(BOOT_TIMER_UNIT):
        mod.snapshotRootOnBoot = True

    return mod
