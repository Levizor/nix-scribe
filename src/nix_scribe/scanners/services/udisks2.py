import configparser
import logging
import os
import re
from functools import partial
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.udisks2 import Udisks2

logger = logging.getLogger(__name__)

udisks2 = Scanner("services.udisks2", phase=ScannerPhase.NORMAL)

UDISKS2_CONFIG_DIR = "/etc/udisks2"
UDISKS2_MAIN_CONF = "udisks2.conf"
UDISKS2_UNIT = "udisks2"
UDEV_RULES_DIR = "/etc/udev/rules.d"

DEFAULT_UDISKS2_CONF: dict[str, dict[str, Any]] = {
    "udisks2": {
        "modules": ["*"],
        "modules_load_preference": "ondemand",
    },
    "defaults": {
        "encryption": "luks2",
    },
}

SHARED_MOUNT_RE = re.compile(
    r'ENV\{UDISKS_FILESYSTEM_SHARED\}\s*:?=\s*"?([01])"?(?:\s*,|\s*$)'
)
DEVICE_SPECIFIC_RE = re.compile(
    r"(?:ENV\{(?:ID_FS_UUID|ID_FS_UUID_ENC|ID_FS_LABEL|ID_FS_LABEL_ENC"
    r"|ID_SERIAL|ID_SERIAL_SHORT|ID_MODEL|ID_WWN)\}|ATTRS?\{|KERNELS?\s*==)"
)

_parse_gkeyfile = partial(parse_ini, delimiters=("=",), comment_prefixes=("#",))


def _normalize_main_conf(parsed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    udisks_section = parsed.get("udisks2")
    if isinstance(udisks_section, dict) and isinstance(
        udisks_section.get("modules"), str
    ):
        parts = [
            part.strip()
            for part in udisks_section["modules"].split(",")
            if part.strip()
        ]
        udisks_section["modules"] = parts if parts else ""

    filtered: dict[str, dict[str, Any]] = {}
    for section, values in parsed.items():
        if not isinstance(values, dict):
            continue
        defaults = DEFAULT_UDISKS2_CONF.get(section, {})
        kept = {
            key: value
            for key, value in values.items()
            if not (key in defaults and value == defaults[key])
        }
        if kept:
            filtered[section] = kept
    return filtered


def _iter_udev_rules(content: str) -> list[str]:
    rules: list[str] = []
    buf = ""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not buf and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            buf += line[:-1]
            continue
        rules.append(buf + line)
        buf = ""
    if buf:
        rules.append(buf)
    return rules


def _detect_mount_on_media(context: SystemContext) -> bool:
    if not context.path_exists(UDEV_RULES_DIR):
        return False

    mount_on_media = False
    for filename in context.list_directory(UDEV_RULES_DIR):
        if not filename.endswith(".rules"):
            continue
        file_path = f"{UDEV_RULES_DIR}/{filename}"
        if not context.path_exists(file_path):
            continue
        if os.path.isdir(context.resolve_path(file_path)):
            continue
        try:
            content = context.read_file(file_path)
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read udev rule %s: %s", file_path, e)
            continue

        for rule in _iter_udev_rules(content):
            if DEVICE_SPECIFIC_RE.search(rule):
                continue
            match = SHARED_MOUNT_RE.search(rule)
            if match:
                mount_on_media = match.group(1) == "1"

    return mount_on_media


def _scan_settings(context: SystemContext) -> dict[str, Any]:
    if not context.path_exists(UDISKS2_CONFIG_DIR):
        return {}

    reader = ConfigReader(context, _parse_gkeyfile)
    settings: dict[str, Any] = {}

    for filename in context.list_directory(UDISKS2_CONFIG_DIR):
        if not filename.endswith(".conf"):
            continue
        file_path = f"{UDISKS2_CONFIG_DIR}/{filename}"
        if not context.path_exists(file_path):
            continue
        if os.path.isdir(context.resolve_path(file_path)):
            continue

        try:
            parsed = reader.read_config(file_path)
        except configparser.Error as e:
            logger.warning("Failed to parse %s: %s", file_path, e)
            continue

        if filename == UDISKS2_MAIN_CONF:
            cleaned = _normalize_main_conf(parsed)
        else:
            cleaned = {
                section: values
                for section, values in parsed.items()
                if isinstance(values, dict) and values
            }

        if cleaned:
            settings[filename] = cleaned

    return settings


@udisks2.scanner()
def scan(context: SystemContext) -> Udisks2 | None:
    if not context.systemctl.exists(UDISKS2_UNIT):
        return None

    mod = Udisks2(enable=True)

    if _detect_mount_on_media(context):
        mod.mountOnMedia = True

    settings = _scan_settings(context)
    if settings:
        mod.settings = settings

    return mod
