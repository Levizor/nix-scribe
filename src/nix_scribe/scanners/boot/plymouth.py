"""Scan Plymouth boot splash configuration across distros.

Reads `/etc/plymouth/plymouthd.conf`, Debian/Ubuntu `update-alternatives` theme symlinks,
and Fedora/Arch `/usr/share/plymouth/plymouthd.defaults`. Emits non-default themes as
comments on `enable` because NixOS requires a matching package in `themePackages`.
"""

import logging
import math
from pathlib import Path

from nix_scribe.export import escape_nix_string, nix_annotated
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.boot.plymouth import Plymouth

logger = logging.getLogger(__name__)

plymouth = Scanner("boot.plymouth", phase=ScannerPhase.NORMAL)

UNIT_NAMES = [
    "plymouth-start.service",
    "plymouth-quit.service",
    "plymouth-quit-wait.service",
]

BINARIES = ["plymouthd", "plymouth"]

CONFIG_PATHS = ["/etc/plymouth/plymouthd.conf"]

DEFAULTS_PATHS = ["/usr/share/plymouth/plymouthd.defaults"]

ALTERNATIVES_PATHS = [
    "/etc/alternatives/default.plymouth",
    "/usr/share/plymouth/themes/default.plymouth",
]

DEFAULT_THEME = "bgrt"
DEFAULT_SHOW_DELAY = 0
DEFAULT_DEVICE_TIMEOUT = "8"


def _parse_show_delay(raw: str) -> int | float | None:
    text = raw.strip()
    if not text:
        return None
    try:
        val: int | float = int(text)
    except ValueError:
        try:
            val = float(text)
        except ValueError:
            return None
    if not math.isfinite(val) or val < 0:
        return None
    return val


def _detect_alternatives_theme(context: SystemContext) -> str | None:
    for path in ALTERNATIVES_PATHS:
        if not context.is_symlink(path):
            continue
        resolved = context.readlink(path, recursive=True)
        if resolved and resolved.endswith(".plymouth"):
            stem = Path(resolved).stem
            if stem and stem != "default":
                return stem
    return None


def _read_daemon_section(context: SystemContext, paths: list[str]) -> dict[str, str]:
    reader = ConfigReader(context, parse_ini, normalize=False)
    config = reader.read_merge_configs_from_paths_list(paths)

    daemon = config.get("Daemon")
    if not isinstance(daemon, dict):
        return {}
    return {str(k): str(v) for k, v in daemon.items()}


@plymouth.scanner()
def scan(context: SystemContext) -> Plymouth | None:
    if context.systemctl.is_masked("plymouth-start.service"):
        return None

    unit_enabled = any(context.systemctl.is_enabled(u) for u in UNIT_NAMES)
    has_config = any(context.path_exists(p) for p in CONFIG_PATHS)
    has_bin = any(context.find_executable_path(b) for b in BINARIES)

    if not (unit_enabled or has_config or has_bin):
        return None

    mod = Plymouth(enable=True)

    daemon = _read_daemon_section(context, CONFIG_PATHS)

    theme = daemon.get("Theme", "").strip()
    if not theme:
        alt_theme = _detect_alternatives_theme(context)
        if alt_theme:
            theme = alt_theme
        else:
            defaults_daemon = _read_daemon_section(context, DEFAULTS_PATHS)
            theme = defaults_daemon.get("Theme", "").strip()
    if theme and theme != DEFAULT_THEME:
        # NixOS build fails if boot.plymouth.theme is not provided by boot.plymouth.themePackages.
        mod.enable = nix_annotated(
            True,
            comment=(
                f"boot.plymouth.theme = {escape_nix_string(theme)};"
                " # requires matching boot.plymouth.themePackages"
            ),
        )

    if "ShowDelay" in daemon:
        delay = _parse_show_delay(daemon["ShowDelay"])
        if delay is None:
            logger.warning("Ignoring invalid ShowDelay value: %r", daemon["ShowDelay"])
        elif delay != DEFAULT_SHOW_DELAY:
            mod.showDelay = delay

    extra_lines: list[str] = []
    for key, value in daemon.items():
        if key in ("Theme", "ShowDelay"):
            continue
        # NixOS emits DeviceTimeout=8 by default; skip it to avoid redundant extraConfig.
        if key == "DeviceTimeout" and value.strip() == DEFAULT_DEVICE_TIMEOUT:
            continue
        extra_lines.append(f"{key}={value}")

    if extra_lines:
        mod.extraConfig = "\n".join(extra_lines)

    return mod
