"""Detect XMonad window manager installations.

Checks for the `xmonad` binary (shipped by `xmonad` on Ubuntu/Arch and
`xmonad-core` on Fedora) or its `/usr/share/xsessions/xmonad.desktop` entry.
Skips `enableContribAndExtras` because Haskell library paths vary by GHC version.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.xmonad import Xmonad

xmonad = Scanner("services.xserver.windowManager.xmonad")

BINARY_NAME = "xmonad"
XSESSION_PATH = "/usr/share/xsessions/xmonad.desktop"


@xmonad.scanner()
def scan(context: SystemContext) -> Xmonad | None:
    if context.find_executable_path(BINARY_NAME) is None and not context.is_file(
        XSESSION_PATH
    ):
        return None
    return Xmonad(enable=True)
