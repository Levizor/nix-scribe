"""Detect i3 window manager installations.

Checks for the `i3` binary (shipped by `i3-wm` on Ubuntu/Arch and `i3` on Fedora)
or its `/usr/share/xsessions/i3.desktop` entry. Leaves user configs under
`$HOME/.i3/config` unmanaged since `/etc/i3/config` is only the distro template.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.i3 import I3

i3 = presence_scanner(
    "services.xserver.windowManager.i3",
    I3,
    binaries=("i3",),
    files=("/usr/share/xsessions/i3.desktop",),
)
