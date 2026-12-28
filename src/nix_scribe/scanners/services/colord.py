"""Scan colord color management daemon presence.

Checks `colord.service` presence across Ubuntu, Fedora, and Arch. colord has no
`/etc` configuration files and its unit is static/D-Bus-activated rather than
enabled via `.wants` symlinks, so presence (unless masked) maps to `enable = true`.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.colord import Colord

colord = presence_scanner(
    "services.colord",
    Colord,
    units=("colord.service",),
    unit_mode="exists",
)
