"""Scan blueman presence via `blueman-mechanism.service` and `blueman-manager`.

Checks unit existence rather than `is_enabled` because `blueman-mechanism.service` is
D-Bus activated across Ubuntu (`/lib/systemd/system`), Fedora, and Arch
(`/usr/lib/systemd/system`). Also falls back to the `blueman-manager` binary. Yields
when `blueman-mechanism.service` is masked.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.blueman import Blueman

blueman = presence_scanner(
    "services.blueman",
    Blueman,
    binaries=("blueman-manager",),
    units=("blueman-mechanism.service",),
    unit_mode="exists",
    mask_units=("blueman-mechanism.service",),
)
