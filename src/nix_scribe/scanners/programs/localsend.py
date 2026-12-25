"""Scan for LocalSend installations.

Detects localsend_app (upstream Flutter binary name) and localsend (AUR and
packaged wrapper name). NixOS enables openFirewall by default, opening TCP and
UDP port 53317.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.localsend import Localsend

localsend = Scanner("programs.localsend")

LOCALSEND_BINARIES = ("localsend_app", "localsend")


@localsend.scanner()
def scan(context: SystemContext) -> Localsend | None:
    if any(context.find_executable_path(b) for b in LOCALSEND_BINARIES):
        return Localsend(enable=True)
    return None
