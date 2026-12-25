"""Scan input-remapper daemon enablement and systemd target wiring.

Checks `input-remapper.service` (Fedora/Arch/AUR) and `input-remapper-daemon.service`
(Ubuntu, aliased to `input-remapper.service`), plus `/etc/input-remapper` presence.
Maps `/etc/systemd/system/*.target.wants/` links to `serviceWantedBy`.
Leaves `enableUdevRules` omitted because NixOS disables it by default (upstream #140).
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.input_remapper import InputRemapper

input_remapper = Scanner("services.input-remapper", phase=ScannerPhase.NORMAL)

UNIT_NAMES = (
    "input-remapper.service",
    "input-remapper-daemon.service",
)
CONFIG_PATHS = ("/etc/input-remapper",)
SYSTEMD_ETC_DIR = "/etc/systemd/system"


def _detect_wanted_by(context: SystemContext) -> list[str]:
    if not context.is_dir(SYSTEMD_ETC_DIR):
        return []

    targets: set[str] = set()
    for entry in context.list_directory(SYSTEMD_ETC_DIR):
        if not entry.endswith(".target.wants"):
            continue
        wants_dir = posixpath.join(SYSTEMD_ETC_DIR, entry)
        if not context.is_dir(wants_dir):
            continue
        for link in context.list_directory(wants_dir):
            if link not in UNIT_NAMES:
                continue
            link_path = posixpath.join(wants_dir, link)
            if not context.is_masked(link_path):
                targets.add(entry.removesuffix(".wants"))

    return sorted(targets)


@input_remapper.scanner()
def scan(context: SystemContext) -> InputRemapper | None:
    enabled = any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES)
    has_config = any(context.path_exists(path) for path in CONFIG_PATHS)
    if not enabled and not has_config:
        return None

    mod = InputRemapper(enable=True)
    wanted_by = _detect_wanted_by(context)
    if wanted_by:
        mod.serviceWantedBy = wanted_by
    return mod
