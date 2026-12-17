"""Detect Awesome window manager installations.

Checks for the `awesome` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/awesome.desktop` entry. Leaves Lua configuration and
optional `luaModules` unmanaged since `/etc/xdg/awesome/rc.lua` is distro default.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.awesome import Awesome

awesome = Scanner("services.xserver.windowManager.awesome")

BINARY_NAME = "awesome"
XSESSION_PATH = "/usr/share/xsessions/awesome.desktop"


@awesome.scanner()
def scan(context: SystemContext) -> Awesome | None:
    if context.find_executable_path(BINARY_NAME) is None and not context.is_file(
        XSESSION_PATH
    ):
        return None
    return Awesome(enable=True)
