"""Detect bspwm window manager installations.

Checks for the `bspwm` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/bspwm.desktop` entry. NixOS starts `sxhkd` automatically
in the bspwm session script, so both `bspwm` and `sxhkd` are claimed on the module.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.bspwm import Bspwm

bspwm = Scanner("services.xserver.windowManager.bspwm")

BINARY_NAME = "bspwm"
XSESSION_PATH = "/usr/share/xsessions/bspwm.desktop"


@bspwm.scanner()
def scan(context: SystemContext) -> Bspwm | None:
    if context.find_executable_path(BINARY_NAME) is None and not context.is_file(
        XSESSION_PATH
    ):
        return None
    return Bspwm(enable=True)
