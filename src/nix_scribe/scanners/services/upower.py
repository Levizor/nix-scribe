"""Scan UPower power-management daemon settings from `/etc/UPower/UPower.conf{,.d}`.

Uses `upower.service` unit presence because UPower is D-Bus activated (static unit) on
Ubuntu, Fedora, and Arch. Rounds fractional thresholds for NixOS's unsigned-int options
and guards the NixOS `allowRiskyCriticalPowerAction` assertion.
"""

import logging
import math
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.upower import Upower

logger = logging.getLogger(__name__)

upower = Scanner("services.upower", phase=ScannerPhase.NORMAL)

UPOWER_UNIT = "upower.service"
UPOWER_CONFIG_PATHS = ["/etc/UPower/UPower.conf", "/etc/UPower/UPower.conf.d"]

BOOL_OPTIONS: dict[str, tuple[str, bool]] = {
    "EnableWattsUpPro": ("enableWattsUpPro", False),
    "NoPollBatteries": ("noPollBatteries", False),
    "IgnoreLid": ("ignoreLid", False),
    "UsePercentageForPolicy": ("usePercentageForPolicy", True),
    "AllowRiskyCriticalPowerAction": ("allowRiskyCriticalPowerAction", False),
}

UINT_OPTIONS: dict[str, tuple[str, int]] = {
    "PercentageLow": ("percentageLow", 20),
    "PercentageCritical": ("percentageCritical", 5),
    "PercentageAction": ("percentageAction", 2),
    "TimeLow": ("timeLow", 1200),
    "TimeCritical": ("timeCritical", 300),
    "TimeAction": ("timeAction", 120),
}

DEFAULT_CRITICAL_POWER_ACTION = "HybridSleep"
VALID_CRITICAL_POWER_ACTIONS = frozenset(
    {"PowerOff", "Hibernate", "HybridSleep", "Suspend", "Ignore"}
)
RISKY_CRITICAL_POWER_ACTIONS = frozenset({"Suspend", "Ignore"})


def _parse_uint(key: str, value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and math.isfinite(value) and value >= 0:
        if value.is_integer():
            return int(value)
        rounded = round(value)
        logger.warning(
            "Rounding fractional UPower value %s=%r to %d for NixOS unsigned integer option",
            key,
            value,
            rounded,
        )
        return rounded
    return None


@upower.scanner()
def scan(context: SystemContext) -> Upower | None:
    # upower.service is D-Bus activated (static) on most distros, so check presence rather than is_enabled.
    if not context.systemctl.exists(UPOWER_UNIT):
        return None

    mod = Upower(enable=True)

    reader = ConfigReader(context, parse_ini, suffix=".conf")
    config = reader.read_merge_configs_from_paths_list(UPOWER_CONFIG_PATHS)

    section = config.get("UPower")
    if not isinstance(section, dict) or not section:
        return mod

    for key, (attr, default) in BOOL_OPTIONS.items():
        if key not in section:
            continue
        parsed = parse_bool(section[key])
        if parsed is None:
            logger.warning(
                "Ignoring invalid boolean value for %s: %r", key, section[key]
            )
            continue
        if parsed != default:
            setattr(mod, attr, parsed)

    for key, (attr, default) in UINT_OPTIONS.items():
        if key not in section:
            continue
        parsed_int = _parse_uint(key, section[key])
        if parsed_int is None:
            logger.warning(
                "Ignoring invalid unsigned integer value for %s: %r", key, section[key]
            )
            continue
        if parsed_int != default:
            setattr(mod, attr, parsed_int)

    if "CriticalPowerAction" in section:
        action = str(section["CriticalPowerAction"]).strip()
        if action not in VALID_CRITICAL_POWER_ACTIONS:
            logger.warning("Ignoring invalid CriticalPowerAction value: %r", action)
        elif action != DEFAULT_CRITICAL_POWER_ACTION:
            # NixOS asserts allowRiskyCriticalPowerAction = true when CriticalPowerAction is Suspend or Ignore.
            if (
                action in RISKY_CRITICAL_POWER_ACTIONS
                and mod.allowRiskyCriticalPowerAction is not True
            ):
                logger.warning(
                    "Ignoring risky CriticalPowerAction=%r because AllowRiskyCriticalPowerAction is not true",
                    action,
                )
            else:
                mod.criticalPowerAction = action

    return mod
