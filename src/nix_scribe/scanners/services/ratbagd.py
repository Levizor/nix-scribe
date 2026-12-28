"""Scan ratbagd presence via `ratbagd.service`.

Checks unit presence rather than `is_enabled` because ratbagd is D-Bus activated
(`dbus-org.freedesktop.ratbag1.service`) across Ubuntu, Fedora, and Arch. Yields
when the unit is masked.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.ratbagd import Ratbagd

ratbagd = presence_scanner(
    "services.ratbagd",
    Ratbagd,
    units=("ratbagd.service",),
    unit_mode="exists",
)
