"""Scan installed XDG desktop portal backends and `/etc/xdg/xdg-desktop-portal` config.

Discovers installed backends from `/usr/share/xdg-desktop-portal/portals/*.portal`,
maps `*portals.conf` into `xdg.portal.config`, and handles `xdg-desktop-portal-wlr`
through `xdg.portal.wlr.enable` and `xdg-desktop-portal-lxqt` through
`xdg.portal.lxqt.enable`.
"""

import configparser
import logging
import os
from typing import Any

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.xdg.portal import XdgPortal

logger = logging.getLogger(__name__)

portal = Scanner("xdg.portal", phase=ScannerPhase.NORMAL)

PORTAL_CONF_DIR = "/etc/xdg/xdg-desktop-portal"
PORTALS_DIRS = [
    "/usr/share/xdg-desktop-portal/portals",
    "/usr/local/share/xdg-desktop-portal/portals",
]
WLR_CONFIG_PATH = "/etc/xdg/xdg-desktop-portal-wlr/config"

PORTAL_PACKAGES: dict[str, str] = {
    "cosmic": "xdg-desktop-portal-cosmic",
    "gnome": "xdg-desktop-portal-gnome",
    "gtk": "xdg-desktop-portal-gtk",
    "hyprland": "xdg-desktop-portal-hyprland",
    "kde": "kdePackages.xdg-desktop-portal-kde",
    "luminous": "xdg-desktop-portal-luminous",
    "lxqt": "lxqt.xdg-desktop-portal-lxqt",
    "phosh": "xdg-desktop-portal-phosh",
    "termfilechooser": "xdg-desktop-portal-termfilechooser",
    "wlr": "xdg-desktop-portal-wlr",
    "xapp": "xdg-desktop-portal-xapp",
}

PORTAL_FILE_SUFFIX = ".portal"
PORTALS_CONF_FILENAME = "portals.conf"
DESKTOP_PORTALS_CONF_SUFFIX = "-portals.conf"


def _detect_installed_portals(context: SystemContext) -> set[str]:
    """Returns recognized portal backend names found in portal description directories."""
    detected: set[str] = set()
    for portals_dir in PORTALS_DIRS:
        if not context.path_exists(portals_dir):
            continue
        for entry in context.list_directory(portals_dir):
            if not entry.endswith(PORTAL_FILE_SUFFIX):
                continue
            entry_path = os.path.join(portals_dir, entry)
            if not context.path_exists(entry_path):
                continue
            if context.is_dir(entry_path):
                continue
            stem = entry.removesuffix(PORTAL_FILE_SUFFIX)
            if stem in PORTAL_PACKAGES:
                detected.add(stem)
            else:
                logger.debug("Ignoring unrecognized portal description file: %s", entry)
    return detected


def _parse_preferred_backends(raw_value: str) -> list[str]:
    return [item.strip() for item in raw_value.split(";") if item.strip()]


def _scan_portals_config(
    context: SystemContext,
) -> dict[str, dict[str, list[str]]]:
    """Reads /etc/xdg/xdg-desktop-portal/*portals.conf files into NixOS xdg.portal.config format."""
    if not context.path_exists(PORTAL_CONF_DIR):
        return {}

    reader = ConfigReader(context, parse_ini, normalize=False)
    result: dict[str, dict[str, list[str]]] = {}

    for filename in context.list_directory(PORTAL_CONF_DIR):
        # NixOS links xdg.portal.config.common to portals.conf and other keys to <desktop>-portals.conf.
        if filename == PORTALS_CONF_FILENAME:
            desktop = "common"
        elif filename.endswith(DESKTOP_PORTALS_CONF_SUFFIX):
            desktop = filename.removesuffix(DESKTOP_PORTALS_CONF_SUFFIX)
            if not desktop:
                continue
        else:
            continue

        file_path = os.path.join(PORTAL_CONF_DIR, filename)
        if not context.path_exists(file_path):
            continue
        if context.is_dir(file_path):
            continue

        try:
            parsed = reader.read_config(file_path)
        except configparser.Error as e:
            logger.warning("Failed to parse %s: %s", file_path, e)
            continue

        preferred = parsed.get("preferred")
        if not isinstance(preferred, dict) or not preferred:
            continue

        entries: dict[str, list[str]] = {}
        for interface, raw_value in preferred.items():
            if not isinstance(raw_value, str):
                continue
            backends = _parse_preferred_backends(raw_value)
            if backends:
                entries[interface] = backends

        if entries:
            result[desktop] = entries

    return result


def _has_wlr_config(context: SystemContext) -> bool:
    return context.is_file(WLR_CONFIG_PATH)


def _scan_wlr_settings(context: SystemContext) -> dict[str, Any]:
    if not _has_wlr_config(context):
        return {}

    reader = ConfigReader(context, parse_ini, normalize=True)
    try:
        parsed = reader.read_config(WLR_CONFIG_PATH)
    except configparser.Error as e:
        logger.warning("Failed to parse %s: %s", WLR_CONFIG_PATH, e)
        return {}

    return {
        section: values
        for section, values in parsed.items()
        if isinstance(values, dict) and values
    }


@portal.scanner()
def scan(context: SystemContext) -> XdgPortal | None:
    installed_portals = _detect_installed_portals(context)
    has_wlr_config = _has_wlr_config(context)

    # NixOS xdg.portal.enable asserts extraPortals != [], so require at least one backend or wlr config.
    if not installed_portals and not has_wlr_config:
        return None

    mod = XdgPortal(enable=True)

    if "wlr" in installed_portals or has_wlr_config:
        mod.wlr_enable = True
        wlr_settings = _scan_wlr_settings(context)
        if wlr_settings:
            mod.wlr_settings = wlr_settings

    if "lxqt" in installed_portals:
        mod.lxqt_enable = True

    # Omit wlr and lxqt from extraPortals because their dedicated enable options add them automatically.
    extra_pkg_attrs = sorted(
        PORTAL_PACKAGES[name]
        for name in installed_portals
        if name not in ("wlr", "lxqt")
    )
    if extra_pkg_attrs:
        mod.extraPortals = nix_with_expr(
            "pkgs", [nix_raw(attr) for attr in extra_pkg_attrs]
        )
        mod.claim(*extra_pkg_attrs)

    portal_config = _scan_portals_config(context)
    if portal_config:
        mod.config = portal_config

    return mod
