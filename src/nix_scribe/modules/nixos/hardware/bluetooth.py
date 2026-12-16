from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Bluetooth(
    NixModule,
    prefix="hardware.bluetooth",
    claims={"bluez"},
):
    """Bluetooth hardware configuration."""

    enable: bool = option(nix_default=False)
    powerOnBoot: bool = option(nix_default=True)
    settings: dict[str, Any] = option()
    input: dict[str, Any] = option()
    network: dict[str, Any] = option()
