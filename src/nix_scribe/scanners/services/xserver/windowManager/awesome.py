"""Detect Awesome window manager installations.

Checks for the `awesome` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/awesome.desktop` entry. Leaves Lua configuration and
optional `luaModules` unmanaged since `/etc/xdg/awesome/rc.lua` is distro default.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.awesome import Awesome

awesome = presence_scanner(
    "services.xserver.windowManager.awesome",
    Awesome,
    binaries=("awesome",),
    files=("/usr/share/xsessions/awesome.desktop",),
)
