"""Scan keyd keyboard remapping service and per-device configs.

Checks ``keyd.service`` enablement and reads ``/etc/keyd/*.conf``.
Arch packages ship ``keyd.service`` and ``/etc/keyd``; each ``<name>.conf``
maps to ``services.keyd.keyboards.<name>``. Device ``[ids]`` use bare lines
with colons, and compound layers (``[a+b]``) go to ``extraConfig`` because
NixOS ``toINI`` sorts ``settings`` keys alphabetically.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.keyd import parse_keyd
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.keyd import Keyd, KeydKeyboardsEntry

keyd = Scanner("services.keyd", phase=ScannerPhase.NORMAL)

UNIT_NAME = "keyd.service"
CONFIG_DIR = "/etc/keyd"


@keyd.scanner()
def scan(context: SystemContext) -> Keyd | None:
    enabled = context.systemctl.is_enabled(UNIT_NAME)
    reader = ConfigReader(context, parse_keyd, normalize=False)

    keyboards: dict[str, KeydKeyboardsEntry] = {}
    for filename in sorted(context.list_directory(CONFIG_DIR)):
        if not filename.endswith(".conf"):
            continue
        file_path = posixpath.join(CONFIG_DIR, filename)
        if not context.is_file(file_path):
            continue

        parsed = reader.read_config(file_path)
        if not parsed:
            continue

        ids: list[str] = parsed.get("ids", [])
        settings: dict[str, dict[str, str]] = parsed.get("sections", {})
        extra_config: str = parsed.get("compound_raw", "")
        if not ids and not settings and not extra_config:
            continue

        entry = KeydKeyboardsEntry()
        if ids:
            entry.ids = ids
        if settings:
            entry.settings = settings
        if extra_config:
            entry.extraConfig = extra_config

        keyboard_name = filename.removesuffix(".conf")
        keyboards[keyboard_name] = entry

    if not enabled and not keyboards:
        return None

    mod = Keyd(enable=True)
    if keyboards:
        mod.keyboards = keyboards
    return mod
