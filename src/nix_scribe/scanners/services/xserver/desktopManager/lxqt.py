"""Scan for the LXQt desktop environment.

Checks for `lxqt-session` or `startlxqt`. Ubuntu and Arch ship both binaries in
`lxqt-session`, while Fedora splits `startlxqt` into `lxqt-x11-session`. Xorg
server enablement is handled independently by `services.xserver`.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.desktopManager.lxqt import Lxqt

lxqt = presence_scanner(
    "services.xserver.desktopManager.lxqt",
    Lxqt,
    binaries=("lxqt-session", "startlxqt"),
)
