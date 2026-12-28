"""Detect bspwm window manager installations.

Checks for the `bspwm` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/bspwm.desktop` entry. NixOS starts `sxhkd` automatically
in the bspwm session script, so both `bspwm` and `sxhkd` are claimed on the module.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.bspwm import Bspwm

bspwm = presence_scanner(
    "services.xserver.windowManager.bspwm",
    Bspwm,
    binaries=("bspwm",),
    files=("/usr/share/xsessions/bspwm.desktop",),
)
