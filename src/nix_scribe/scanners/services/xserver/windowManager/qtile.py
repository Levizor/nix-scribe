"""Detect Qtile window manager installations.

Checks for the `qtile` binary (Fedora/Arch packages or pip installs under
`/usr/local/bin`) or its X11/Wayland session desktop files. NixOS manages both
X11 and Wayland Qtile sessions under `services.xserver.windowManager.qtile`.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.qtile import Qtile

qtile = presence_scanner(
    "services.xserver.windowManager.qtile",
    Qtile,
    binaries=("qtile",),
    files=(
        "/usr/share/xsessions/qtile.desktop",
        "/usr/share/wayland-sessions/qtile-wayland.desktop",
    ),
)
