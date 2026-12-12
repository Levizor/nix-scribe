import configparser
import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.logind import Logind

logger = logging.getLogger(__name__)

logind = Scanner("services.logind", phase=ScannerPhase.NORMAL)

LOGIND_PATHS = ["/etc/systemd/logind.conf", "/etc/systemd/logind.conf.d"]
TYPED_BOOL_OPTIONS = frozenset({"KillUserProcesses"})


@logind.scanner()
def scan(context: SystemContext) -> Logind | None:
    reader = ConfigReader(context, parse_ini, suffix=".conf")
    try:
        config = reader.read_merge_configs_from_paths_list(LOGIND_PATHS)
    except (OSError, UnicodeDecodeError, configparser.Error) as e:
        logger.warning("Failed to read logind configuration: %s", e)
        return None

    raw_login = config.get("Login")
    if not isinstance(raw_login, dict) or not raw_login:
        return None

    settings: dict[str, Any] = {}
    for key, value in raw_login.items():
        if key in TYPED_BOOL_OPTIONS:
            parsed = parse_bool(value)
            if parsed is None:
                logger.warning("Ignoring invalid boolean value for %s: %r", key, value)
                continue
            settings[key] = parsed
        else:
            settings[key] = value

    if not settings:
        return None

    return Logind(settings_Login=settings)
