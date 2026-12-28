"""Scan polkit authorization rules, `polkitd.conf`, and `pkexec` setuid state.

Detects polkit via `polkit.service` unit presence (D-Bus activated across distros),
D-Bus service files, `/etc/polkit-1/polkitd.conf`, and `/etc/polkit-1/rules.d/*.rules`.
Also extracts custom `ExecStart` flags from systemd overrides into `extraArgs`.
"""

import logging
import posixpath
import shlex
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.polkit import parse_polkit_rules
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.security.polkit import Polkit

logger = logging.getLogger(__name__)

polkit = Scanner("security.polkit", phase=ScannerPhase.NORMAL)

RULES_PATHS = ["/etc/polkit-1/rules.d"]
POLKITD_CONF_PATHS = ["/etc/polkit-1/polkitd.conf"]
DBUS_SERVICE_PATHS = [
    "/usr/share/dbus-1/system-services/org.freedesktop.PolicyKit1.service"
]
POLKIT_UNIT = "polkit.service"
SYSTEMD_OVERRIDE_DIRS = [
    "/etc/systemd/system",
    "/run/systemd/system",
]
PKEXEC_PATHS = ["/usr/bin/pkexec", "/bin/pkexec", "/usr/sbin/pkexec"]

DEFAULT_ADMIN_IDENTITIES = ["unix-group:wheel"]
DEFAULT_EXTRA_ARGS = ["--no-debug", "--log-level=notice"]
DEFAULT_EXPIRATION_SECONDS = 300
# Fedora's legacy pkla-compat shim invokes /usr/bin/pkla-* binaries absent on NixOS.
IGNORED_RULE_FILES = frozenset({"49-polkit-pkla-compat.rules"})


def _scan_settings(context: SystemContext) -> dict[str, Any]:
    reader = ConfigReader(context, parse_ini, normalize=True)
    raw = reader.read_merge_configs_from_paths_list(POLKITD_CONF_PATHS)

    if not raw:
        return {}

    settings: dict[str, Any] = {}
    for section, values in raw.items():
        if not isinstance(values, dict) or not values:
            continue
        section_values = dict(values)
        if section == "Polkitd" and "ExpirationSeconds" in section_values:
            exp = section_values["ExpirationSeconds"]
            if isinstance(exp, bool) or not isinstance(exp, int) or exp <= 0:
                logger.warning(
                    "Ignoring invalid Polkitd.ExpirationSeconds value: %r", exp
                )
                del section_values["ExpirationSeconds"]
            elif exp == DEFAULT_EXPIRATION_SECONDS:
                del section_values["ExpirationSeconds"]
        if section_values:
            settings[section] = section_values

    return settings


def _scan_extra_args(context: SystemContext) -> list[str]:
    # Exclude vendor /usr/lib and /lib units whose stock `--no-debug` differs from NixOS defaults.
    unit = context.systemctl.read_unit(POLKIT_UNIT, search_paths=SYSTEMD_OVERRIDE_DIRS)
    if unit is None:
        return []

    exec_start = unit.get("Service", "ExecStart")
    if not exec_start:
        return []

    try:
        parts = shlex.split(exec_start)
    except ValueError as e:
        logger.warning("Failed to parse polkit.service ExecStart %r: %s", exec_start, e)
        return []

    if len(parts) <= 1:
        return []

    args = parts[1:]
    if args == DEFAULT_EXTRA_ARGS:
        return []
    return args


@polkit.scanner()
def scan(context: SystemContext) -> Polkit | None:
    if context.systemctl.is_masked(POLKIT_UNIT):
        return None

    rules_reader = ConfigReader(
        context,
        parse_polkit_rules,
        normalize=False,
        suffix=".rules",
    )
    rule_files = [
        path
        for base in RULES_PATHS
        for path in context.list_files(base, suffix=".rules")
        if posixpath.basename(path) not in IGNORED_RULE_FILES
    ]
    parsed_rules = (
        rules_reader.read_merge_configs_from_paths_list(rule_files)
        if rule_files
        else {}
    )
    admin_rules: list[list[str]] = parsed_rules.get("admin_rules", [])
    extra_rules: list[str] = parsed_rules.get("rules", [])

    # polkit.service is D-Bus activated (static) on Ubuntu, Fedora, and Arch, so check presence instead of is_enabled.
    has_unit = context.systemctl.exists(POLKIT_UNIT)
    has_dbus = any(context.path_exists(p) for p in DBUS_SERVICE_PATHS)
    has_conf = any(context.path_exists(p) for p in POLKITD_CONF_PATHS)
    has_rules = bool(admin_rules or extra_rules)

    if not has_unit and not has_dbus and not has_conf and not has_rules:
        return None

    mod = Polkit(enable=True)

    if any(context.is_setuid(p) for p in PKEXEC_PATHS):
        mod.enablePkexecWrapper = True

    # Polkit evaluates addAdminRule callbacks in lexicographic order and applies the first match.
    if admin_rules and admin_rules[0] != DEFAULT_ADMIN_IDENTITIES:
        mod.adminIdentities = admin_rules[0]

    if extra_rules:
        mod.extraConfig = "\n\n".join(extra_rules)

    settings = _scan_settings(context)
    if settings:
        mod.settings = settings

    extra_args = _scan_extra_args(context)
    if extra_args:
        mod.extraArgs = extra_args

    return mod
