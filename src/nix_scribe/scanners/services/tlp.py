"""Scan TLP power management and `tlp-pd` settings from `/etc/tlp.d` and `/etc/tlp.conf`.

Follows TLP's precedence order (`/etc/tlp.d/*.conf` then `/etc/tlp.conf`) and expands
`+=` append directives against `/usr/share/tlp/defaults.conf` because NixOS
`services.tlp.settings` only emits `=` assignments.
"""

import logging
import re
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.tlp import parse_tlp_config
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.tlp import Tlp

logger = logging.getLogger(__name__)

tlp = Scanner("services.tlp", phase=ScannerPhase.NORMAL)

TLP_UNIT = "tlp.service"
TLP_PD_UNIT = "tlp-pd.service"

# TLP evaluates drop-ins first and lets /etc/tlp.conf override them.
TLP_CONFIG_PATHS = [
    "/etc/tlp.d",
    "/etc/tlp.conf",
]
TLP_DEFAULTS_PATH = "/usr/share/tlp/defaults.conf"

_CANONICAL_INT_RE = re.compile(r"-?[1-9][0-9]*")


def _apply_entries(
    entries: list[dict[str, str]],
    *,
    defaults: dict[str, str] | None = None,
) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for entry in entries:
        key = entry["key"]
        op = entry["op"]
        value = entry["value"]
        if op == "=":
            resolved[key] = value
        elif op == "+=":
            if key in resolved:
                base = resolved[key]
            elif defaults is not None:
                base = defaults.get(key, "")
            else:
                base = ""
            if base and value:
                resolved[key] = f"{base} {value}"
            else:
                resolved[key] = base or value
    return resolved


def _coerce_setting_value(value: str) -> int | str | list[str]:
    if not value:
        return ""

    tokens = value.split()
    if not tokens:
        return ""
    if len(tokens) > 1:
        return tokens

    token = tokens[0]
    if token == "0" or _CANONICAL_INT_RE.fullmatch(token):
        return int(token)
    return token


@tlp.scanner()
def scan(context: SystemContext) -> Tlp | None:
    tlp_enabled = context.systemctl.is_enabled(TLP_UNIT)
    pd_enabled = context.systemctl.is_enabled(TLP_PD_UNIT)
    if not tlp_enabled and not pd_enabled:
        return None

    reader = ConfigReader(context, parse_tlp_config, normalize=False, suffix=".conf")
    merged = reader.read_merge_configs_from_paths_list(TLP_CONFIG_PATHS)
    entries: list[dict[str, str]] = merged.get("entries", [])

    defaults: dict[str, str] | None = None
    # NixOS services.tlp.settings only emits "=" lines, so resolve "+=" appends against vendor defaults here.
    if any(entry["op"] == "+=" for entry in entries) and context.path_exists(
        TLP_DEFAULTS_PATH
    ):
        default_entries: list[dict[str, str]] = reader.read_config(
            TLP_DEFAULTS_PATH
        ).get("entries", [])
        defaults = _apply_entries(default_entries)

    resolved = _apply_entries(entries, defaults=defaults)

    settings: dict[str, Any] = {
        key: _coerce_setting_value(value) for key, value in resolved.items()
    }

    mod = Tlp(enable=True)
    if pd_enabled:
        mod.pd_enable = True
    if settings:
        mod.settings = settings

    return mod
