"""Scan fprintd presence via `fprintd.service` and OEM TOD drivers.

Checks unit presence rather than `is_enabled` because `fprintd.service` is a static
D-Bus-activated unit on Ubuntu, Fedora, and Arch. `/etc/fprintd.conf` only configures
`[storage]` and is ignored because NixOS `services.fprintd` exposes no settings option.

Scans `/usr/lib`, `/usr/lib64`, and Debian/Ubuntu multiarch `tod-1` directories for
known libfprint Touch OEM Driver `.so` plugins. Unknown plugins are skipped because
NixOS `fprintd.nix` accesses `cfg.tod.driver.driverPath` without a default when
`tod.enable = true`.
"""

import logging
import posixpath
import re

from nix_scribe.export import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.fprintd import Fprintd, FprintdTod

logger = logging.getLogger(__name__)

fprintd = Scanner("services.fprintd", phase=ScannerPhase.NORMAL)

FPRINTD_UNIT = "fprintd.service"
TOD_DRIVER_DIRS = (
    "/usr/lib/libfprint-2/tod-1",
    "/usr/lib64/libfprint-2/tod-1",
    "/usr/lib/x86_64-linux-gnu/libfprint-2/tod-1",
)

# Verified against nixpkgs libfprint-2-tod1-* package.nix install phases.
# Goodix OEM plugins include a version suffix (e.g. libfprint-tod-goodix-550a-0.0.9.so).
TOD_DRIVER_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^libfprint-2-tod-1-broadcom-cv3plus\.so$"),
        "libfprint-2-tod1-broadcom-cv3plus",
    ),
    (
        re.compile(r"^libfprint-2-tod-1-broadcom\.so$"),
        "libfprint-2-tod1-broadcom",
    ),
    (
        re.compile(r"^libfprint-2-tod1-elan\.so$"),
        "libfprint-2-tod1-elan",
    ),
    (
        re.compile(r"^libfprint-tod-goodix-550a(?:-[\d.]+)?\.so$"),
        "libfprint-2-tod1-goodix-550a",
    ),
    (
        re.compile(r"^libfprint-tod-goodix-53xc(?:-[\d.]+)?\.so$"),
        "libfprint-2-tod1-goodix",
    ),
    (
        re.compile(r"^libfprint-tod-vfs009x\.so$"),
        "libfprint-2-tod1-vfs0090",
    ),
)


def _match_tod_driver(filename: str) -> str | None:
    for pattern, pkg_attr in TOD_DRIVER_PATTERNS:
        if pattern.fullmatch(filename):
            return pkg_attr
    return None


def _detect_tod_driver(context: SystemContext) -> str | None:
    matched: list[str] = []
    seen: set[str] = set()
    unknown: list[str] = []

    for directory in TOD_DRIVER_DIRS:
        for path in context.list_files(directory, suffix=".so"):
            filename = posixpath.basename(path)
            pkg_attr = _match_tod_driver(filename)
            if pkg_attr is None:
                if filename not in unknown:
                    unknown.append(filename)
                continue
            if pkg_attr not in seen:
                seen.add(pkg_attr)
                matched.append(pkg_attr)

    if unknown:
        logger.warning(
            "Skipping unknown fprintd TOD driver(s) with no nixpkgs mapping: %s",
            ", ".join(sorted(unknown)),
        )

    if not matched:
        return None

    if len(matched) > 1:
        logger.warning(
            "Multiple fprintd TOD drivers found (%s); NixOS supports one, using %s",
            ", ".join(matched),
            matched[0],
        )

    return matched[0]


@fprintd.scanner()
def scan(context: SystemContext) -> Fprintd | None:
    if not context.systemctl.exists(FPRINTD_UNIT):
        return None

    mod = Fprintd(enable=True)
    driver_attr = _detect_tod_driver(context)
    if driver_attr is not None:
        mod.tod = FprintdTod(
            enable=True,
            driver=nix_raw(f"pkgs.{driver_attr}"),
        )
        mod.claim("fprintd-tod", driver_attr)

    return mod
