"""Scan GeoClue 2 daemon settings from `/etc/geoclue/geoclue.conf` and `conf.d`.

Uses `geoclue.service` unit presence because GeoClue 2 is D-Bus activated (static unit)
across Ubuntu, Fedora, and Arch. Reads GLib GKeyFile sections (`#` comments, `=` only),
splits `geoclue-demo-agent` out of `[agent].whitelist` into `enableDemoAgent`, and reads
`/etc/geolocation` when `[static-source]` is enabled. The `[ip]` section introduced in
newer GeoClue releases has no NixOS option and is ignored instead of mapped to `appConfig`.
"""

import logging
from functools import partial
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_number
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.geoclue2 import (
    Geoclue2,
    Geoclue2AppConfigEntry,
)

logger = logging.getLogger(__name__)

geoclue2 = Scanner("services.geoclue2", phase=ScannerPhase.NORMAL)

GEOCLUE_UNIT = "geoclue.service"
GEOCLUE_CONFIG_PATHS = ["/etc/geoclue/geoclue.conf", "/etc/geoclue/conf.d"]
GEOLOCATION_PATH = "/etc/geolocation"

DEMO_AGENT_ID = "geoclue-demo-agent"
KNOWN_SECTIONS = frozenset(
    {
        "agent",
        "ip",
        "network-nmea",
        "3g",
        "cdma",
        "modem-gps",
        "wifi",
        "compass",
        "static-source",
    }
)

SOURCE_ENABLE_OPTIONS: dict[str, str] = {
    "network-nmea": "enableNmea",
    "3g": "enable3G",
    "cdma": "enableCDMA",
    "modem-gps": "enableModemGPS",
    "wifi": "enableWifi",
}

WIFI_STR_OPTIONS: dict[str, str] = {
    "url": "geoProviderUrl",
    "submission-url": "submissionUrl",
    "submission-nick": "submissionNick",
}

# GeoClue uses GLib GKeyFile syntax ("=" delimiters and "#" comments only).
_parse_gkeyfile = partial(parse_ini, delimiters=("=",), comment_prefixes=("#",))


def _split_semicolon_list(raw: Any) -> list[str]:
    if not isinstance(raw, str):
        return []
    return [item.strip() for item in raw.split(";") if item.strip()]


def _read_static_location(
    context: SystemContext,
) -> tuple[int | float, int | float, int | float, int | float] | None:
    if not context.is_file(GEOLOCATION_PATH):
        return None
    content = context.read_file(GEOLOCATION_PATH)
    if not content:
        return None
    lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(lines) < 4:
        return None
    lat = parse_number(lines[0], minimum=-90, maximum=90)
    lon = parse_number(lines[1], minimum=-180, maximum=180)
    alt = parse_number(lines[2])
    acc = parse_number(lines[3])
    if lat is None or lon is None or alt is None or acc is None or acc <= 0:
        return None
    return lat, lon, alt, acc


def _apply_agent(mod: Geoclue2, section: dict[str, Any]) -> None:
    if "whitelist" not in section:
        return
    entries = _split_semicolon_list(section["whitelist"])
    mod.enableDemoAgent = DEMO_AGENT_ID in entries
    mod.whitelistedAgents = [e for e in entries if e != DEMO_AGENT_ID]


def _apply_wifi(mod: Geoclue2, section: dict[str, Any]) -> None:
    for key, attr in WIFI_STR_OPTIONS.items():
        raw = section.get(key)
        if isinstance(raw, str) and raw.strip():
            setattr(mod, attr, raw.strip())
    if "submit-data" in section:
        parsed = parse_bool(section["submit-data"])
        if parsed is not None:
            mod.submitData = parsed


def _apply_app_config(mod: Geoclue2, config: dict[str, Any]) -> None:
    apps: dict[str, Geoclue2AppConfigEntry] = {}
    for section_name, section in config.items():
        if section_name in KNOWN_SECTIONS or not isinstance(section, dict):
            continue
        allowed = parse_bool(section.get("allowed"))
        system = parse_bool(section.get("system"))
        # NixOS appConfig submodules require both isAllowed and isSystem.
        if allowed is None or system is None:
            logger.warning(
                "Skipping incomplete GeoClue appConfig section [%s]", section_name
            )
            continue
        entry = Geoclue2AppConfigEntry(isAllowed=allowed, isSystem=system)
        users = _split_semicolon_list(section.get("users"))
        if users:
            entry.users = users
        apps[section_name] = entry
    if apps:
        mod.appConfig = apps


@geoclue2.scanner()
def scan(context: SystemContext) -> Geoclue2 | None:
    # geoclue.service is D-Bus activated (static) on most distros, so check presence rather than is_enabled.
    if not context.systemctl.exists(GEOCLUE_UNIT):
        return None

    mod = Geoclue2(enable=True)
    reader = ConfigReader(context, _parse_gkeyfile, suffix=".conf")
    config = reader.read_merge_configs_from_paths_list(GEOCLUE_CONFIG_PATHS)
    if not config:
        return mod

    agent = config.get("agent")
    if isinstance(agent, dict):
        _apply_agent(mod, agent)

    for section_name, attr in SOURCE_ENABLE_OPTIONS.items():
        section = config.get(section_name)
        if isinstance(section, dict) and "enable" in section:
            parsed = parse_bool(section["enable"])
            if parsed is not None:
                setattr(mod, attr, parsed)

    wifi = config.get("wifi")
    if isinstance(wifi, dict):
        _apply_wifi(mod, wifi)

    static_src = config.get("static-source")
    if isinstance(static_src, dict) and parse_bool(static_src.get("enable")) is True:
        location = _read_static_location(context)
        # NixOS requires all four static* values whenever enableStatic = true.
        if location is not None:
            mod.enableStatic = True
            (
                mod.staticLatitude,
                mod.staticLongitude,
                mod.staticAltitude,
                mod.staticAccuracy,
            ) = location
        else:
            logger.debug(
                "Skipping enableStatic because %s is missing or invalid",
                GEOLOCATION_PATH,
            )

    _apply_app_config(mod, config)
    return mod
