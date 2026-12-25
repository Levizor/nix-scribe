"""Scan thermald enablement, systemd ExecStart flags, and custom XML config.

Checks `thermald.service` enablement across Ubuntu, Fedora, and Arch, reads
optional overrides under `/etc/systemd/system` and `/run/systemd/system` for
`--ignore-cpuid-check`, `--loglevel=debug`, and `--config-file`, and falls back
to `/etc/thermald/thermal-conf.xml` when present. Distro-shipped
`thermal-cpu-cdev-order.xml` and `thermald-features.xml` are ignored.
"""

import logging
import shlex
from pathlib import Path

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.thermald import Thermald

logger = logging.getLogger(__name__)

thermald = Scanner("services.thermald", phase=ScannerPhase.NORMAL)

THERMALD_UNIT = "thermald.service"
DEFAULT_CONFIG_PATH = "/etc/thermald/thermal-conf.xml"
SYSTEMD_OVERRIDE_DIRS = [
    "/etc/systemd/system",
    "/run/systemd/system",
]


def _parse_exec_start_flags(exec_start: str) -> tuple[bool, bool, str | None]:
    """Extract (debug, ignore_cpuid_check, config_file) from an ExecStart line."""
    try:
        parts = shlex.split(exec_start)
    except ValueError as e:
        logger.warning(
            "Failed to parse thermald.service ExecStart %r: %s", exec_start, e
        )
        return False, False, None

    debug = False
    ignore_cpuid_check = False
    config_file: str | None = None

    idx = 1
    while idx < len(parts):
        arg = parts[idx]
        if arg == "--ignore-cpuid-check":
            ignore_cpuid_check = True
        elif arg == "--loglevel=debug":
            debug = True
        elif arg == "--loglevel" and idx + 1 < len(parts):
            debug = parts[idx + 1] == "debug"
            idx += 1
        elif arg.startswith("--config-file="):
            value = arg.split("=", 1)[1].strip()
            config_file = value or None
        elif arg == "--config-file" and idx + 1 < len(parts):
            value = parts[idx + 1].strip()
            config_file = value or None
            idx += 1
        idx += 1

    return debug, ignore_cpuid_check, config_file


def _scan_override_flags(context: SystemContext) -> tuple[bool, bool, str | None]:
    unit = context.systemctl.read_unit(
        THERMALD_UNIT, search_paths=SYSTEMD_OVERRIDE_DIRS
    )
    if unit is None:
        return False, False, None

    exec_start = unit.get("Service", "ExecStart")
    if not exec_start:
        return False, False, None

    return _parse_exec_start_flags(exec_start)


def _load_config_asset(context: SystemContext, path: str) -> Asset | None:
    if not context.is_file(path):
        return None
    content = context.read_file(path)
    if not content or not content.strip():
        return None
    target_filename = f"thermald-{Path(path).name}"
    return Asset(target_filename, content)


@thermald.scanner()
def scan(context: SystemContext) -> Thermald | None:
    if context.systemctl.is_masked(THERMALD_UNIT):
        return None
    if not context.systemctl.is_enabled(THERMALD_UNIT):
        return None

    debug, ignore_cpuid_check, override_config = _scan_override_flags(context)

    mod = Thermald(enable=True)
    if debug:
        mod.debug = True
    if ignore_cpuid_check:
        mod.ignoreCpuidCheck = True

    # NixOS runs with --adaptive when configFile is null; only set it for a custom XML file.
    config_path = override_config or DEFAULT_CONFIG_PATH
    asset = _load_config_asset(context, config_path)
    if asset is not None:
        mod.configFile = asset

    return mod
