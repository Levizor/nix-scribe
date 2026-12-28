"""Scan Flatpak installation presence via the `flatpak` binary or `/var/lib/flatpak`.

Works identically across Ubuntu, Fedora, and Arch. NixOS `services.flatpak` asserts
`xdg.portal.enable = true`, which is satisfied in full system scans by `xdg.portal`
or desktop manager modules; `fuse3` is left unclaimed because other tools share it.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.flatpak import Flatpak

flatpak = presence_scanner(
    "services.flatpak",
    Flatpak,
    binaries=("flatpak",),
    dirs=("/var/lib/flatpak",),
)
