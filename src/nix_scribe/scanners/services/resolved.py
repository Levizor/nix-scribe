import configparser
import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.resolved import Resolved

logger = logging.getLogger(__name__)

resolved = Scanner("services.resolved", phase=ScannerPhase.NORMAL)

UNIT_NAME = "systemd-resolved.service"
RESOLVED_PATHS = ["/etc/systemd/resolved.conf", "/etc/systemd/resolved.conf.d"]

LIST_OPTIONS = frozenset({"DNS", "FallbackDNS", "Domains"})
BOOL_OPTIONS = frozenset(
    {
        "DNSSEC",
        "DNSOverTLS",
        "LLMNR",
        "MulticastDNS",
        "Cache",
        "CacheFromLocalhost",
        "DNSStubListener",
        "ReadEtcHosts",
        "ResolveUnicastSingleLabel",
    }
)


def _normalize_resolve_settings(raw: dict[str, Any]) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    for key, value in raw.items():
        if key in LIST_OPTIONS:
            items = str(value).split()
            settings[key] = items if items else ""
        elif key in BOOL_OPTIONS:
            parsed = parse_bool(value)
            settings[key] = parsed if parsed is not None else value
        else:
            settings[key] = value
    return settings


@resolved.scanner()
def scan(context: SystemContext) -> Resolved | None:
    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    mod = Resolved(enable=True)

    reader = ConfigReader(context, parse_ini, suffix=".conf")
    try:
        config = reader.read_merge_configs_from_paths_list(RESOLVED_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse resolved configuration: %s", e)
        return mod

    raw_resolve = config.get("Resolve")
    if not isinstance(raw_resolve, dict) or not raw_resolve:
        return mod

    settings = _normalize_resolve_settings(raw_resolve)
    if settings:
        mod.settings_Resolve = settings

    return mod
