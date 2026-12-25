"""Scan fwupd daemon settings from `/etc/fwupd/fwupd.conf`.

Uses `fwupd.service` unit presence because fwupd is D-Bus activated (static unit) on
Ubuntu, Fedora, and Arch. Parses GLib GKeyFile `[fwupd]` and `[uefi_capsule]` sections
into `daemonSettings` and `uefiCapsuleSettings`; omits `extraRemotes` and
`extraTrustedKeys` because distro-bundled defaults vary across fwupd versions.
"""

import logging
from functools import partial
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int, parse_number
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fwupd import Fwupd

logger = logging.getLogger(__name__)

fwupd = Scanner("services.fwupd", phase=ScannerPhase.NORMAL)

FWUPD_UNIT = "fwupd.service"
FWUPD_CONFIG_PATH = "/etc/fwupd/fwupd.conf"

LIST_KEYS = frozenset({"DisabledDevices", "DisabledPlugins"})

# fwupd.conf uses GLib GKeyFile syntax ("=" delimiters and "#" comments only),
# keeping ";" available as the list separator inside values.
_parse_gkeyfile = partial(parse_ini, delimiters=("=",), comment_prefixes=("#",))


def _coerce_value(raw: str) -> bool | int | float | str:
    stripped = raw.strip()
    if stripped.lower() in ("true", "false"):
        parsed_bool = parse_bool(stripped)
        if parsed_bool is not None:
            return parsed_bool
    parsed_int = parse_int(stripped)
    if parsed_int is not None:
        return parsed_int
    parsed_num = parse_number(stripped)
    if parsed_num is not None:
        return parsed_num
    return stripped


def _normalize_daemon_settings(section: dict[str, str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, raw in section.items():
        if key in LIST_KEYS:
            items = [item.strip() for item in raw.split(";") if item.strip()]
            if items:
                result[key] = items
            continue
        if key == "EspLocation":
            path = raw.strip()
            # NixOS types daemonSettings.EspLocation as lib.types.path.
            if path.startswith("/"):
                result[key] = path
            else:
                logger.warning("Ignoring non-absolute fwupd EspLocation: %r", raw)
            continue
        if key == "TestDevices":
            # Internal NixOS option intended for CI testing only.
            continue
        result[key] = _coerce_value(raw)
    return result


def _normalize_section(section: dict[str, str]) -> dict[str, Any]:
    return {key: _coerce_value(raw) for key, raw in section.items()}


@fwupd.scanner()
def scan(context: SystemContext) -> Fwupd | None:
    # fwupd.service is D-Bus activated (static) on most distros, so check presence rather than is_enabled.
    if not context.systemctl.exists(FWUPD_UNIT):
        return None

    mod = Fwupd(enable=True)
    if not context.path_exists(FWUPD_CONFIG_PATH):
        return mod

    config = ConfigReader(context, _parse_gkeyfile, normalize=False).read_config(
        FWUPD_CONFIG_PATH
    )

    daemon_section = config.get("fwupd")
    if isinstance(daemon_section, dict) and daemon_section:
        daemon_settings = _normalize_daemon_settings(daemon_section)
        if daemon_settings:
            mod.daemonSettings = daemon_settings

    capsule_section = config.get("uefi_capsule")
    if isinstance(capsule_section, dict) and capsule_section:
        capsule_settings = _normalize_section(capsule_section)
        if capsule_settings:
            mod.uefiCapsuleSettings = capsule_settings

    return mod
