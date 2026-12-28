"""Scan `systemd-resolved` configuration and DNS delegate drop-ins.

Reads `/etc/systemd/resolved.conf`, `/etc/systemd/resolved.conf.d/*.conf`, and
`/etc/systemd/dns-delegate.d/*.dns-delegate` when `systemd-resolved.service` is enabled.
Normalizes list and boolean options while preserving systemd tri-state strings.
"""

import configparser
import logging
import os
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
DNS_DELEGATE_DIR = "/etc/systemd/dns-delegate.d"
DNS_DELEGATE_SUFFIX = ".dns-delegate"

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

DELEGATE_LIST_OPTIONS = frozenset({"DNS", "Domains"})
DELEGATE_BOOL_OPTIONS = frozenset({"DefaultRoute"})


def _normalize_section(
    raw: dict[str, Any],
    list_options: frozenset[str],
    bool_options: frozenset[str],
) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    for key, value in raw.items():
        if key in list_options:
            items = str(value).split()
            # NixOS unitOption drops empty lists; emit "" so systemd-resolved sees an explicit reset (e.g. FallbackDNS=).
            settings[key] = items if items else ""
        elif key in bool_options:
            parsed = parse_bool(value)
            # Preserve systemd non-boolean modes like "opportunistic", "allow-downgrade", or "resolve".
            settings[key] = parsed if parsed is not None else value
        else:
            settings[key] = value
    return settings


def _scan_resolve_settings(context: SystemContext) -> dict[str, Any]:
    reader = ConfigReader(context, parse_ini, suffix=".conf", normalize=True)
    try:
        config = reader.read_merge_configs_from_paths_list(RESOLVED_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse resolved configuration: %s", e)
        return {}

    raw_resolve = config.get("Resolve")
    if not isinstance(raw_resolve, dict) or not raw_resolve:
        return {}

    return _normalize_section(raw_resolve, LIST_OPTIONS, BOOL_OPTIONS)


def _scan_dns_delegates(context: SystemContext) -> dict[str, dict[str, Any]]:
    if not context.path_exists(DNS_DELEGATE_DIR):
        return {}

    reader = ConfigReader(context, parse_ini, normalize=True)
    delegates: dict[str, dict[str, Any]] = {}

    for filename in context.list_directory(DNS_DELEGATE_DIR):
        if not filename.endswith(DNS_DELEGATE_SUFFIX):
            continue
        name = filename.removesuffix(DNS_DELEGATE_SUFFIX)
        if not name:
            continue

        file_path = os.path.join(DNS_DELEGATE_DIR, filename)
        if context.is_masked(file_path):
            continue
        if not context.path_exists(file_path):
            continue
        if context.is_dir(file_path):
            continue

        try:
            config = reader.read_config(file_path)
        except configparser.Error as e:
            logger.warning("Failed to parse dns-delegate file %s: %s", file_path, e)
            continue

        raw_delegate = config.get("Delegate")
        if not isinstance(raw_delegate, dict) or not raw_delegate:
            continue

        delegate_settings = _normalize_section(
            raw_delegate, DELEGATE_LIST_OPTIONS, DELEGATE_BOOL_OPTIONS
        )
        if delegate_settings:
            delegates[name] = {"Delegate": delegate_settings}

    return delegates


@resolved.scanner()
def scan(context: SystemContext) -> Resolved | None:
    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    mod = Resolved(enable=True)

    settings = _scan_resolve_settings(context)
    if settings:
        mod.settings_Resolve = settings

    delegates = _scan_dns_delegates(context)
    if delegates:
        mod.dnsDelegates = delegates

    return mod
