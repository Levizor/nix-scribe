"""Scan Flatpak installation presence via the `flatpak` binary or `/var/lib/flatpak`.

Works identically across Ubuntu, Fedora, and Arch. NixOS `services.flatpak` asserts
`xdg.portal.enable = true`, which is satisfied in full system scans by `xdg.portal`
or desktop manager modules; `fuse3` is left unclaimed because other tools share it.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.flatpak import Flatpak

flatpak = Scanner("services.flatpak", phase=ScannerPhase.NORMAL)

FLATPAK_BINARY = "flatpak"
FLATPAK_STATE_DIR = "/var/lib/flatpak"


@flatpak.scanner()
def scan(context: SystemContext) -> Flatpak | None:
    if not context.find_executable_path(FLATPAK_BINARY) and not context.is_dir(
        FLATPAK_STATE_DIR
    ):
        return None

    return Flatpak(enable=True)
