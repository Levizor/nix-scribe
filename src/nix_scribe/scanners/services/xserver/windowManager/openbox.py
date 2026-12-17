"""Detect Openbox window manager installations.

Checks for the `openbox` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/openbox.desktop` entry. Upstream NixOS only exposes `enable`
and launches `openbox-session` with user configs under `$HOME/.config/openbox`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.openbox import Openbox

openbox = Scanner("services.xserver.windowManager.openbox")

BINARY_NAME = "openbox"
XSESSION_PATH = "/usr/share/xsessions/openbox.desktop"


@openbox.scanner()
def scan(context: SystemContext) -> Openbox | None:
    if context.find_executable_path(BINARY_NAME) is None and not context.is_file(
        XSESSION_PATH
    ):
        return None
    return Openbox(enable=True)
