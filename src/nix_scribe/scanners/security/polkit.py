import configparser
import logging
import shlex
import stat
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
SYSTEMD_OVERRIDE_UNIT_PATH = "/etc/systemd/system/polkit.service"
SYSTEMD_OVERRIDE_PATHS = [
    SYSTEMD_OVERRIDE_UNIT_PATH,
    "/etc/systemd/system/polkit.service.d",
]
PKEXEC_PATHS = ["/usr/bin/pkexec", "/bin/pkexec", "/usr/sbin/pkexec"]

DEFAULT_ADMIN_IDENTITIES = ["unix-group:wheel"]
DEFAULT_EXTRA_ARGS = ["--no-debug", "--log-level=notice"]
DEFAULT_EXPIRATION_SECONDS = 300


def _is_masked(context: SystemContext) -> bool:
    if context.is_symlink(SYSTEMD_OVERRIDE_UNIT_PATH):
        target = context.readlink(SYSTEMD_OVERRIDE_UNIT_PATH)
        if target and (target == "/dev/null" or target.endswith("/dev/null")):
            return True
    return False


def _has_setuid_pkexec(context: SystemContext) -> bool:
    for path in PKEXEC_PATHS:
        if not context.path_exists(path):
            continue
        try:
            st = context.resolve_path(path).stat()
            if st.st_mode & stat.S_ISUID:
                return True
        except OSError:
            continue
    return False


def _scan_settings(context: SystemContext) -> dict[str, Any]:
    reader = ConfigReader(context, parse_ini)
    try:
        raw = reader.read_merge_configs_from_paths_list(POLKITD_CONF_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse polkitd.conf: %s", e)
        return {}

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
    reader = ConfigReader(context, parse_ini, normalize=False, suffix=".conf")
    try:
        unit_cfg = reader.read_merge_configs_from_paths_list(SYSTEMD_OVERRIDE_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse polkit.service override: %s", e)
        return []

    service = unit_cfg.get("Service")
    if not isinstance(service, dict):
        return []

    exec_start = service.get("ExecStart")
    if not isinstance(exec_start, str) or not exec_start.strip():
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
    if _is_masked(context):
        return None

    rules_reader = ConfigReader(
        context,
        parse_polkit_rules,
        normalize=False,
        suffix=".rules",
    )
    parsed_rules = rules_reader.read_merge_configs_from_paths_list(RULES_PATHS)
    admin_rules: list[list[str]] = parsed_rules.get("admin_rules", [])
    extra_rules: list[str] = parsed_rules.get("rules", [])

    has_unit = context.systemctl.exists("polkit")
    has_dbus = any(context.path_exists(p) for p in DBUS_SERVICE_PATHS)
    has_conf = any(context.path_exists(p) for p in POLKITD_CONF_PATHS)
    has_rules = bool(admin_rules or extra_rules)

    if not has_unit and not has_dbus and not has_conf and not has_rules:
        return None

    mod = Polkit(enable=True)

    if _has_setuid_pkexec(context):
        mod.enablePkexecWrapper = True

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
