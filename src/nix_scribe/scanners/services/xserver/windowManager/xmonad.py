"""Detect XMonad window manager installations.

Checks for the `xmonad` binary (shipped by `xmonad` on Ubuntu/Arch and
`xmonad-core` on Fedora) or its `/usr/share/xsessions/xmonad.desktop` entry.
Skips `enableContribAndExtras` because Haskell library paths vary by GHC version.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.xmonad import Xmonad

xmonad = presence_scanner(
    "services.xserver.windowManager.xmonad",
    Xmonad,
    binaries=("xmonad",),
    files=("/usr/share/xsessions/xmonad.desktop",),
)
