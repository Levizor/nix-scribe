import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.environment import parse_environment
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.environment.variables import EnvironmentVariables

logger = logging.getLogger(__name__)

variables = Scanner("environment.variables", phase=ScannerPhase.NORMAL)

ENVIRONMENT_PATHS = ["/etc/environment", "/etc/environment.d"]

SYSTEM_PATH_VARS = frozenset(
    {
        "PATH",
        "MANPATH",
        "INFOPATH",
        "LIBEXEC_PATH",
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "LD_AUDIT",
        "XDG_DATA_DIRS",
        "XDG_CONFIG_DIRS",
        "XCURSOR_PATH",
        "GTK_PATH",
        "QTWEBKIT_PLUGIN_PATH",
        "TERMINFO_DIRS",
    }
)

MODULE_MANAGED_VARS = frozenset(
    {
        "LANG",
        "LANGUAGE",
        "LOCALE_ARCHIVE",
        "TZ",
        "TZDIR",
    }
)

NIXOS_INTERNAL_VARS = frozenset(
    {
        "NIX_PATH",
        "NIX_PROFILES",
        "NIX_USER_PROFILE_DIR",
        "NIXPKGS_CONFIG",
        "NIX_SSL_CERT_FILE",
        "NIX_DEBUG_INFO_DIRS",
        "__NIXOS_SET_ENVIRONMENT_DONE",
    }
)

SESSION_RUNTIME_VARS = frozenset(
    {
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "PWD",
        "OLDPWD",
        "SHLVL",
        "HOSTNAME",
        "MAIL",
        "TERM",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "DBUS_SESSION_BUS_ADDRESS",
        "SSH_AUTH_SOCK",
        "SSH_AGENT_PID",
        "GPG_AGENT_INFO",
        "XDG_RUNTIME_DIR",
        "XDG_SESSION_ID",
        "XDG_SESSION_TYPE",
        "XDG_SESSION_CLASS",
        "XDG_SESSION_DESKTOP",
        "XDG_CURRENT_DESKTOP",
        "XDG_SEAT",
        "XDG_VTNR",
    }
)

IGNORED_VARS = (
    SYSTEM_PATH_VARS | MODULE_MANAGED_VARS | NIXOS_INTERNAL_VARS | SESSION_RUNTIME_VARS
)


def _is_user_env_var(key: str, value: str) -> bool:
    if not value:
        return False
    if key in IGNORED_VARS or key.startswith("LC_"):
        return False
    return True


@variables.scanner()
def scan(context: SystemContext) -> EnvironmentVariables | None:
    reader = ConfigReader(
        context,
        parse_environment,
        normalize=False,
        suffix=".conf",
    )
    try:
        raw_vars = reader.read_merge_configs_from_paths_list(ENVIRONMENT_PATHS)
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("Failed to read environment configuration: %s", e)
        return None

    filtered = {
        key: str(val)
        for key, val in raw_vars.items()
        if _is_user_env_var(key, str(val))
    }

    if not filtered:
        return None

    return EnvironmentVariables(variables=filtered)
