"""Detect i3 window manager installations.

Checks for the `i3` binary (shipped by `i3-wm` on Ubuntu/Arch and `i3` on Fedora)
or its `/usr/share/xsessions/i3.desktop` entry. Leaves user configs under
`$HOME/.i3/config` unmanaged since `/etc/i3/config` is only the distro template.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.i3 import I3

i3 = Scanner("services.xserver.windowManager.i3")

BINARY_NAME = "i3"
XSESSION_PATH = "/usr/share/xsessions/i3.desktop"


@i3.scanner()
def scan(context: SystemContext) -> I3 | None:
    if context.find_executable_path(BINARY_NAME) is None and not context.is_file(
        XSESSION_PATH
    ):
        return None
    return I3(enable=True)
