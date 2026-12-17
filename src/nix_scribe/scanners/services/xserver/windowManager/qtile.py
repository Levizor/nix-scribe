"""Detect Qtile window manager installations.

Checks for the `qtile` binary (Fedora/Arch packages or pip installs under
`/usr/local/bin`) or its X11/Wayland session desktop files. NixOS manages both
X11 and Wayland Qtile sessions under `services.xserver.windowManager.qtile`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.qtile import Qtile

qtile = Scanner("services.xserver.windowManager.qtile")

BINARY_NAME = "qtile"
SESSION_PATHS = [
    "/usr/share/xsessions/qtile.desktop",
    "/usr/share/wayland-sessions/qtile-wayland.desktop",
]


@qtile.scanner()
def scan(context: SystemContext) -> Qtile | None:
    if context.find_executable_path(BINARY_NAME) is None and not any(
        context.is_file(path) for path in SESSION_PATHS
    ):
        return None
    return Qtile(enable=True)
