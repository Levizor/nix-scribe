import logging
import os

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.cups import parse_cups_config
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.printing import Printing

logger = logging.getLogger(__name__)

printing = Scanner("services.printing", phase=ScannerPhase.NORMAL)

SERVICE_UNITS = [
    "cups.service",
    "org.cups.cupsd.service",
]

SOCKET_UNITS = [
    "cups.socket",
    "org.cups.cupsd.socket",
]

BROWSED_UNIT = "cups-browsed.service"

SYSTEMD_ETC_DIR = "/etc/systemd/system"
SOCKET_WANTS_DIR = "/etc/systemd/system/sockets.target.wants"

CUPSD_CONF_PATHS = ["/etc/cups/cupsd.conf"]
CUPS_FILES_CONF_PATHS = ["/etc/cups/cups-files.conf"]
CLIENT_CONF_PATHS = ["/etc/cups/client.conf"]
BROWSED_CONF_PATHS = ["/etc/cups/cups-browsed.conf"]
SNMP_CONF_PATHS = ["/etc/cups/snmp.conf"]

DEFAULT_LISTEN_ADDRESSES = ["localhost:631"]
DEFAULT_ALLOW_FROM = ["localhost"]
DEFAULT_LOG_LEVEL = "info"
DEFAULT_TEMP_DIR = "/tmp"
DEFAULT_SNMP_LINES = (
    ["Address @LOCAL"],
    ["Address @LOCAL", "Community public"],
)


def _is_masked(context: SystemContext, path: str) -> bool:
    if not context.is_symlink(path):
        return False
    target = context.readlink(path)
    return bool(target and (target == "/dev/null" or target.endswith("/dev/null")))


def _is_socket_enabled(context: SystemContext, socket_name: str) -> bool:
    if _is_masked(context, f"{SYSTEMD_ETC_DIR}/{socket_name}"):
        return False

    link_path = f"{SOCKET_WANTS_DIR}/{socket_name}"
    if context.is_symlink(link_path):
        target = context.readlink(link_path)
        if not target or target == "/dev/null" or target.endswith("/dev/null"):
            return False
        guest_target = (
            target
            if os.path.isabs(target)
            else os.path.normpath(f"{SOCKET_WANTS_DIR}/{target}")
        )
        return context.path_exists(guest_target)

    return context.path_exists(link_path)


def _parse_cups_bool(value: str) -> bool | None:
    lower = value.strip().lower()
    if lower in {"yes", "on", "true", "1"}:
        return True
    if lower in {"no", "off", "false", "0"}:
        return False
    return None


def _extract_allow_target(value: str) -> str | None:
    stripped = value.strip()
    if not stripped:
        return None
    parts = stripped.split(None, 1)
    if parts[0].lower() == "from" and len(parts) == 2:
        return parts[1].strip() or None
    return stripped


@printing.scanner()
def scan(context: SystemContext) -> Printing | None:
    service_enabled = any(context.systemctl.is_enabled(u) for u in SERVICE_UNITS)
    service_exists = any(context.systemctl.exists(u) for u in SERVICE_UNITS)
    socket_enabled = service_exists and any(
        _is_socket_enabled(context, u) for u in SOCKET_UNITS
    )
    if not service_enabled and not socket_enabled:
        return None

    mod = Printing(enable=True)
    if service_enabled and not socket_enabled:
        mod.startWhenNeeded = False

    reader = ConfigReader(context, parse_cups_config, normalize=False)

    cupsd_conf = reader.read_merge_configs_from_paths_list(CUPSD_CONF_PATHS)
    listen_addresses: list[str] = []
    default_shared: bool | None = None
    browsing: bool | None = None
    web_interface: bool | None = None
    log_level: str | None = None

    for directive in cupsd_conf.get("directives", []):
        name = directive["name"]
        value = directive["value"]
        if name == "listen" and value:
            if not value.startswith("/") and value not in listen_addresses:
                listen_addresses.append(value)
        elif name == "port" and value.isdigit():
            addr = f"*:{value}"
            if addr not in listen_addresses:
                listen_addresses.append(addr)
        elif name == "defaultshared":
            parsed_bool = _parse_cups_bool(value)
            if parsed_bool is not None:
                default_shared = parsed_bool
        elif name == "browsing":
            parsed_bool = _parse_cups_bool(value)
            if parsed_bool is not None:
                browsing = parsed_bool
        elif name == "webinterface":
            parsed_bool = _parse_cups_bool(value)
            if parsed_bool is not None:
                web_interface = parsed_bool
        elif name == "loglevel" and value:
            log_level = value.lower()

    allow_from: list[str] = []
    for section in cupsd_conf.get("sections", []):
        if section["type"] == "location" and section["arg"] == "/":
            for directive in section.get("directives", []):
                if directive["name"] == "allow":
                    target = _extract_allow_target(directive["value"])
                    if target and target not in allow_from:
                        allow_from.append(target)

    if listen_addresses and listen_addresses != DEFAULT_LISTEN_ADDRESSES:
        mod.listenAddresses = listen_addresses
    if allow_from and [a.lower() for a in allow_from] != DEFAULT_ALLOW_FROM:
        mod.allowFrom = allow_from
    if default_shared is True:
        mod.defaultShared = True
    if browsing is True:
        mod.browsing = True
    if web_interface is False:
        mod.webInterface = False
    if log_level and log_level != DEFAULT_LOG_LEVEL:
        mod.logLevel = log_level

    cups_files_conf = reader.read_merge_configs_from_paths_list(CUPS_FILES_CONF_PATHS)
    temp_dir: str | None = None
    for directive in cups_files_conf.get("directives", []):
        if directive["name"] == "tempdir" and directive["value"].startswith("/"):
            temp_dir = directive["value"]
    if temp_dir and temp_dir != DEFAULT_TEMP_DIR:
        mod.tempDir = temp_dir

    if context.systemctl.is_enabled(BROWSED_UNIT):
        mod.browsed_enable = True
        browsed_conf = reader.read_merge_configs_from_paths_list(BROWSED_CONF_PATHS)
        browsed_lines = [d["raw"] for d in browsed_conf.get("directives", [])]
        if browsed_lines:
            mod.browsedConf = "\n".join(browsed_lines)

    client_conf = reader.read_merge_configs_from_paths_list(CLIENT_CONF_PATHS)
    client_lines = [d["raw"] for d in client_conf.get("directives", [])]
    if client_lines:
        mod.clientConf = "\n".join(client_lines)

    snmp_conf = reader.read_merge_configs_from_paths_list(SNMP_CONF_PATHS)
    snmp_lines = [d["raw"] for d in snmp_conf.get("directives", [])]
    if snmp_lines and snmp_lines not in DEFAULT_SNMP_LINES:
        mod.snmpConf = "\n".join(snmp_lines)

    return mod
