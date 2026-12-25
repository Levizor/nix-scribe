"""Detect AppImage support and binfmt registrations.

Checks PATH for appimagelauncher/appimage-run binaries and resolves shadowed
binfmt.d(5) drop-ins across /etc/binfmt.d and /usr/lib/binfmt.d. Maps matching
binfmt registrations to programs.appimage.binfmt and enables the module when
either a binary or registration is present.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.binfmt import parse_binfmt
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.appimage import Appimage

appimage = Scanner("programs.appimage")

BINFMT_DIRS = ["/etc/binfmt.d", "/usr/lib/binfmt.d"]
APPIMAGE_BINARIES = ("appimagelauncher", "appimagelauncher-lite", "appimage-run")
APPIMAGE_MAGICS = (r"AI\x01", r"AI\x02")


def _is_appimage_registration(name: str, entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    magic = str(entry.get("magic", ""))
    if any(marker in magic for marker in APPIMAGE_MAGICS):
        return True
    interpreter = str(entry.get("interpreter", ""))
    return "appimage" in name.lower() or "appimage" in interpreter.lower()


@appimage.scanner()
def scan(context: SystemContext) -> Appimage | None:
    has_binary = any(context.find_executable_path(b) for b in APPIMAGE_BINARIES)
    reader = ConfigReader(context, parse_binfmt, normalize=False, suffix=".conf")
    registrations = reader.read_shadowed_configs(BINFMT_DIRS)
    has_binfmt = any(
        _is_appimage_registration(name, entry) for name, entry in registrations.items()
    )

    if not has_binary and not has_binfmt:
        return None

    mod = Appimage(enable=True)
    if has_binfmt:
        mod.binfmt = True
    return mod
