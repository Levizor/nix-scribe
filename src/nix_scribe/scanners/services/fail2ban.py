"""Scan Fail2ban service state, jail overrides, and daemon overrides.

Checks `fail2ban.service` (Ubuntu/Fedora/Arch) and `fail2ban.socket` (Arch),
then reads override files in Fail2ban precedence order: `jail.d/*.conf`,
`jail.local`, `jail.d/*.local` and `fail2ban.d/*.conf`, `fail2ban.local`,
`fail2ban.d/*.local`. Stock `jail.conf`, `fail2ban.conf`, and distro default
drop-ins (`defaults-debian.conf`, `00-firewalld.conf`, `00-systemd.conf`) are
skipped so they do not override NixOS firewall/backend defaults.
"""

import logging
import posixpath
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.fail2ban import (
    coerce_fail2ban_atom,
    parse_fail2ban_ini,
    split_fail2ban_list,
)
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fail2ban import (
    Fail2ban,
    Fail2banBantimeIncrement,
)

logger = logging.getLogger(__name__)

fail2ban = Scanner("services.fail2ban", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["fail2ban.service", "fail2ban.socket"]

JAIL_D_DIR = "/etc/fail2ban/jail.d"
JAIL_LOCAL_PATH = "/etc/fail2ban/jail.local"
FAIL2BAN_D_DIR = "/etc/fail2ban/fail2ban.d"
FAIL2BAN_LOCAL_PATH = "/etc/fail2ban/fail2ban.local"

# Stock distro drop-ins configure packaging defaults (e.g. firewalld/nftables/systemd)
# rather than user overrides and would clobber NixOS firewall action defaults.
STOCK_JAIL_D_FILES = frozenset(
    {
        "defaults-debian.conf",
        "00-firewalld.conf",
        "00-systemd.conf",
    }
)

IGNORED_SECTIONS = frozenset({"INCLUDES"})

# Keys set unconditionally on jails.DEFAULT.settings by nixpkgs fail2ban.nix
# (without mkDefault); emitting them there causes conflicting-definition errors.
DEFAULT_HANDLED_KEYS = frozenset(
    {
        "bantime",
        "maxretry",
        "ignoreip",
        "banaction",
        "banaction_allports",
        "backend",
        "bantime.increment",
        "bantime.factor",
        "bantime.formula",
        "bantime.maxtime",
        "bantime.multipliers",
        "bantime.overalljails",
        "bantime.rndtime",
    }
)


def _ordered_config_paths(
    context: SystemContext,
    dropin_dir: str,
    local_file: str,
    *,
    skip_conf_files: frozenset[str] = frozenset(),
) -> list[str]:
    paths = [
        path
        for path in context.list_files(dropin_dir, suffix=".conf")
        if posixpath.basename(path) not in skip_conf_files
    ]
    paths.append(local_file)
    paths.extend(context.list_files(dropin_dir, suffix=".local"))
    return paths


def _reindent_multiline(value: str) -> str:
    # Re-indent continuation lines so formats.ini/formats.keyValue emit valid Fail2ban INI.
    return value.replace("\n", "\n  ")


def _format_ini_atom(value: str) -> bool | int | float | str:
    atom = coerce_fail2ban_atom(value)
    if isinstance(atom, str) and "\n" in atom:
        return _reindent_multiline(atom)
    return atom


def _read_merged_jail_sections(
    reader: ConfigReader, paths: list[str]
) -> dict[str, dict[str, str]]:
    # Merge per file with lowercased keys to match configparser's optionxform = str.lower
    # so mixed-case overrides replace earlier keys across files instead of duplicating them.
    merged: dict[str, dict[str, str]] = {}
    for path in paths:
        if not reader.context.path_exists(path):
            continue
        parsed = reader.read_config(path)
        for section, values in parsed.items():
            target = merged.setdefault(section, {})
            for key, value in values.items():
                target[key.lower()] = value
    return merged


def _apply_bantime_increment(mod: Fail2ban, defaults: dict[str, str]) -> None:
    inc = Fail2banBantimeIncrement()
    has_any = False

    if "bantime.increment" in defaults:
        enabled = parse_bool(defaults["bantime.increment"])
        if enabled is not None:
            inc.enable = enabled
            has_any = True

    if "bantime.overalljails" in defaults:
        overall = parse_bool(defaults["bantime.overalljails"])
        if overall is not None:
            inc.overalljails = overall
            has_any = True

    formula = defaults.get("bantime.formula", "").strip()
    multipliers = defaults.get("bantime.multipliers", "").strip()
    if formula and multipliers:
        # NixOS asserts formula and multipliers cannot both be set; Fail2ban prefers multipliers.
        logger.warning(
            "Both bantime.formula and bantime.multipliers are set in Fail2ban [DEFAULT]; "
            "keeping multipliers to satisfy NixOS assertion"
        )
        formula = ""

    str_fields = {
        "factor": defaults.get("bantime.factor", "").strip(),
        "formula": formula,
        "maxtime": defaults.get("bantime.maxtime", "").strip(),
        "multipliers": multipliers,
        "rndtime": defaults.get("bantime.rndtime", "").strip(),
    }
    for attr, value in str_fields.items():
        if value:
            setattr(inc, attr, _reindent_multiline(value))
            has_any = True

    if has_any:
        mod.bantime_increment = inc


def _apply_jail_config(mod: Fail2ban, sections: dict[str, dict[str, str]]) -> None:
    jails: dict[str, Any] = {}

    defaults = {
        key.lower(): value for key, value in sections.get("DEFAULT", {}).items()
    }
    if defaults:
        backend = defaults.get("backend", "").strip()
        if backend and backend.lower() != "systemd":
            logger.warning(
                "Dropping non-systemd Fail2ban [DEFAULT] backend %r; "
                'nixpkgs fail2ban.nix hardcodes backend = "systemd"',
                backend,
            )

        bantime = defaults.get("bantime", "").strip()
        if bantime:
            mod.bantime = _reindent_multiline(bantime)

        if "maxretry" in defaults:
            maxretry = parse_int(defaults["maxretry"], minimum=0)
            if maxretry is not None:
                mod.maxretry = maxretry

        if "ignoreip" in defaults:
            ignore_ips = split_fail2ban_list(defaults["ignoreip"])
            if ignore_ips:
                mod.ignoreIP = ignore_ips

        banaction = defaults.get("banaction", "").strip()
        if banaction:
            mod.banaction = _reindent_multiline(banaction)

        banaction_allports = defaults.get("banaction_allports", "").strip()
        if banaction_allports:
            mod.banaction_allports = _reindent_multiline(banaction_allports)

        _apply_bantime_increment(mod, defaults)

        extra_defaults = {
            key: _format_ini_atom(value)
            for key, value in defaults.items()
            if key not in DEFAULT_HANDLED_KEYS
        }
        if extra_defaults:
            # jails.DEFAULT.enabled is readOnly in fail2ban.nix; emit settings only.
            jails["DEFAULT"] = {"settings": extra_defaults}

    for section, values in sections.items():
        if section == "DEFAULT" or section in IGNORED_SECTIONS or not values:
            continue

        entry: dict[str, Any] = {}
        settings: dict[str, Any] = {}
        for key, value in values.items():
            lowered = key.lower()
            if lowered == "enabled":
                enabled = parse_bool(value)
                if enabled is not None:
                    entry["enabled"] = enabled
                continue
            settings[key] = _format_ini_atom(value)

        if settings:
            entry["settings"] = settings
        if entry:
            jails[section] = entry

    if jails:
        mod.jails = jails


def _build_daemon_settings(
    sections: dict[str, dict[str, str]],
) -> dict[str, dict[str, Any]]:
    daemon: dict[str, dict[str, Any]] = {}
    for section, values in sections.items():
        if section in IGNORED_SECTIONS or not values:
            continue
        rendered: dict[str, Any] = {}
        for key, value in values.items():
            if (
                section == "Definition"
                and key.lower() == "socket"
                and not value.strip()
            ):
                logger.warning(
                    "Skipping empty Fail2ban Definition.socket override to preserve "
                    "systemd.sockets.fail2ban.listenStreams"
                )
                continue
            rendered[key] = _format_ini_atom(value)
        if rendered:
            daemon[section] = rendered
    return daemon


@fail2ban.scanner()
def scan(context: SystemContext) -> Fail2ban | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    mod = Fail2ban(enable=True)
    # Disable automatic normalization so string-typed options like bantime and
    # bantime-increment.factor are not coerced into ints before mapping.
    reader = ConfigReader(context, parse_fail2ban_ini, normalize=False)

    jail_paths = _ordered_config_paths(
        context,
        JAIL_D_DIR,
        JAIL_LOCAL_PATH,
        skip_conf_files=STOCK_JAIL_D_FILES,
    )
    jail_sections = _read_merged_jail_sections(reader, jail_paths)
    if jail_sections:
        _apply_jail_config(mod, jail_sections)

    daemon_paths = _ordered_config_paths(context, FAIL2BAN_D_DIR, FAIL2BAN_LOCAL_PATH)
    daemon_sections = reader.read_merge_configs_from_paths_list(daemon_paths)
    daemon_settings = _build_daemon_settings(daemon_sections)
    if daemon_settings:
        mod.daemonSettings = daemon_settings

    return mod
