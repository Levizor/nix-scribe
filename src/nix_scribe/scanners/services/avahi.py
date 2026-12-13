import configparser
import logging
import os
from typing import Any

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.nsswitch import parse_nsswitch
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.avahi import Avahi

logger = logging.getLogger(__name__)

avahi = Scanner("services.avahi", phase=ScannerPhase.NORMAL)

SERVICE_UNIT = "avahi-daemon.service"
SOCKET_UNIT = "avahi-daemon.socket"
SOCKET_WANT_PATHS = [
    f"/etc/systemd/system/sockets.target.wants/{SOCKET_UNIT}",
]
SOCKET_MASK_PATHS = [
    f"/etc/systemd/system/{SOCKET_UNIT}",
]

AVAHI_CONFIG_PATHS = ["/etc/avahi/avahi-daemon.conf"]
AVAHI_SERVICES_DIR = "/etc/avahi/services"
NSSWITCH_PATHS = ["/etc/nsswitch.conf"]

TYPED_BOOL_OPTIONS: dict[str, frozenset[str]] = {
    "server": frozenset(
        {
            "use-ipv4",
            "use-ipv6",
            "allow-point-to-point",
            "host-name-from-machine-id",
            "check-response-ttl",
            "use-iff-running",
            "disallow-other-stacks",
        }
    ),
    "publish": frozenset(
        {
            "disable-publishing",
            "disable-user-service-publishing",
            "publish-addresses",
            "publish-hinfo",
            "publish-workstation",
            "publish-domain",
            "add-service-cookie",
            "publish-resolv-conf-dns-servers",
            "publish-aaaa-on-ipv4",
            "publish-a-on-ipv6",
        }
    ),
    "reflector": frozenset({"enable-reflector", "reflect-ipv"}),
}

STRICT_TYPED_BOOL_OPTIONS: dict[str, frozenset[str]] = {
    "server": frozenset({"use-ipv4", "use-ipv6", "allow-point-to-point"}),
    "publish": frozenset(
        {
            "disable-publishing",
            "disable-user-service-publishing",
            "publish-addresses",
            "publish-hinfo",
            "publish-workstation",
            "publish-domain",
        }
    ),
    "reflector": frozenset({"enable-reflector"}),
}

TYPED_LIST_OPTIONS: dict[str, frozenset[str]] = {
    "server": frozenset({"browse-domains", "allow-interfaces", "deny-interfaces"}),
    "publish": frozenset({"publish-dns-servers"}),
    "reflector": frozenset({"reflect-filters"}),
}

TYPED_INT_OPTIONS: dict[str, frozenset[str]] = {
    "server": frozenset(
        {
            "cache-entries-max",
            "clients-max",
            "objects-per-client-max",
            "entries-per-entry-group-max",
            "ratelimit-interval-usec",
            "ratelimit-burst",
        }
    ),
    "rlimits": frozenset(
        {
            "rlimit-as",
            "rlimit-core",
            "rlimit-data",
            "rlimit-fsize",
            "rlimit-nofile",
            "rlimit-stack",
            "rlimit-nproc",
        }
    ),
}

MDNS4_SERVICES = frozenset({"mdns4_minimal", "mdns_minimal", "mdns4", "mdns"})
MDNS6_SERVICES = frozenset({"mdns6_minimal", "mdns_minimal", "mdns6", "mdns"})
MDNS_FULL_SERVICES = frozenset({"mdns4", "mdns6", "mdns"})


def _is_masked_path(context: SystemContext, path: str) -> bool:
    if context.is_symlink(path):
        target = context.readlink(path)
        if target and (target == "/dev/null" or target.endswith("/dev/null")):
            return True
    return False


def _is_socket_enabled(context: SystemContext) -> bool:
    if any(_is_masked_path(context, p) for p in SOCKET_MASK_PATHS):
        return False
    return any(
        not _is_masked_path(context, p) and context.path_exists(p)
        for p in SOCKET_WANT_PATHS
    )


def _is_avahi_enabled(context: SystemContext) -> bool:
    if context.systemctl.is_enabled(SERVICE_UNIT):
        return True
    if not context.systemctl.exists(SERVICE_UNIT):
        return False
    return _is_socket_enabled(context)


def _parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_avahi_settings(
    raw_config: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], bool]:
    settings: dict[str, dict[str, Any]] = {}
    wide_area = False

    for section, entries in raw_config.items():
        if not isinstance(entries, dict):
            continue

        section_settings: dict[str, Any] = {}
        bool_keys = TYPED_BOOL_OPTIONS.get(section, frozenset())
        strict_bool_keys = STRICT_TYPED_BOOL_OPTIONS.get(section, frozenset())
        list_keys = TYPED_LIST_OPTIONS.get(section, frozenset())
        int_keys = TYPED_INT_OPTIONS.get(section, frozenset())

        for key, raw_val in entries.items():
            if not isinstance(raw_val, str):
                section_settings[key] = raw_val
                continue

            val = raw_val.strip()
            if not val:
                continue

            if section == "wide-area" and key == "enable-wide-area":
                parsed_wa = parse_bool(val)
                if parsed_wa is None:
                    logger.warning(
                        "Ignoring invalid boolean value for wide-area.%s: %r",
                        key,
                        raw_val,
                    )
                elif parsed_wa:
                    wide_area = True
                continue

            if key in bool_keys:
                parsed_bool = parse_bool(val)
                if parsed_bool is None:
                    if key in strict_bool_keys:
                        logger.warning(
                            "Ignoring invalid boolean value for %s.%s: %r",
                            section,
                            key,
                            raw_val,
                        )
                        continue
                    section_settings[key] = val
                else:
                    section_settings[key] = parsed_bool
            elif key in list_keys:
                items = _parse_csv(val)
                if items:
                    section_settings[key] = items
            elif key in int_keys:
                try:
                    section_settings[key] = int(val)
                except ValueError:
                    logger.warning(
                        "Ignoring invalid integer value for %s.%s: %r",
                        section,
                        key,
                        raw_val,
                    )
            else:
                section_settings[key] = val

        if section_settings:
            settings[section] = section_settings

    return settings, wide_area


def _scan_service_files(context: SystemContext) -> dict[str, Asset]:
    if not context.path_exists(AVAHI_SERVICES_DIR):
        return {}

    service_files: dict[str, Asset] = {}
    for filename in context.list_directory(AVAHI_SERVICES_DIR):
        if not filename.endswith(".service"):
            continue
        name = filename[: -len(".service")]
        if not name:
            continue

        file_path = os.path.join(AVAHI_SERVICES_DIR, filename)
        if not context.path_exists(file_path):
            continue
        if os.path.isdir(context.resolve_path(file_path)):
            continue

        try:
            content = context.read_file(file_path)
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read Avahi service file %s: %s", file_path, e)
            continue

        service_files[name] = Asset(f"avahi-{name}.service", content)

    return service_files


def _scan_nssmdns(context: SystemContext) -> tuple[bool, bool, bool]:
    reader = ConfigReader(context, parse_nsswitch, normalize=False)
    nsswitch = reader.read_merge_configs_from_paths_list(NSSWITCH_PATHS)
    hosts_services = nsswitch.get("hosts", [])
    if not isinstance(hosts_services, list):
        return False, False, False

    nssmdns4 = any(service in MDNS4_SERVICES for service in hosts_services)
    nssmdns6 = any(service in MDNS6_SERVICES for service in hosts_services)
    nssmdns_full = any(service in MDNS_FULL_SERVICES for service in hosts_services)
    return nssmdns4, nssmdns6, nssmdns_full


@avahi.scanner()
def scan(context: SystemContext) -> Avahi | None:
    if not _is_avahi_enabled(context):
        return None

    mod = Avahi(enable=True)

    ini_reader = ConfigReader(context, parse_ini, normalize=False)
    try:
        raw_config = ini_reader.read_merge_configs_from_paths_list(AVAHI_CONFIG_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse Avahi configuration: %s", e)
        raw_config = {}

    if raw_config:
        settings, wide_area = _parse_avahi_settings(raw_config)
        if settings:
            mod.settings = settings
        if wide_area:
            mod.wideArea = True

    service_files = _scan_service_files(context)
    if service_files:
        mod.extraServiceFiles = service_files

    nssmdns4, nssmdns6, nssmdns_full = _scan_nssmdns(context)
    if nssmdns4:
        mod.nssmdns4 = True
    if nssmdns6:
        mod.nssmdns6 = True
    if nssmdns_full:
        mod.nssmdnsFull = True

    return mod
