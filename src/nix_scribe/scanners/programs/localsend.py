"""Scan for LocalSend installations.

Detects localsend_app (upstream Flutter binary name) and localsend (AUR and
packaged wrapper name). NixOS enables openFirewall by default, opening TCP and
UDP port 53317.
"""

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.programs.localsend import Localsend

localsend = presence_scanner(
    "programs.localsend",
    Localsend,
    binaries=("localsend_app", "localsend"),
    open_firewall_ports=(
        PortClaim("tcp", 53317),
        PortClaim("udp", 53317),
    ),
)
