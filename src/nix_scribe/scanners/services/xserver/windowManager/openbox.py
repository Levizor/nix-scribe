"""Detect Openbox window manager installations.

Checks for the `openbox` binary across Ubuntu, Fedora, and Arch or its
`/usr/share/xsessions/openbox.desktop` entry. Upstream NixOS only exposes `enable`
and launches `openbox-session` with user configs under `$HOME/.config/openbox`.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.openbox import Openbox

openbox = presence_scanner(
    "services.xserver.windowManager.openbox",
    Openbox,
    binaries=("openbox",),
    files=("/usr/share/xsessions/openbox.desktop",),
)
