from nix_scribe.lib.nix_module import NixModule, option


class SteamHardware(
    NixModule,
    prefix="hardware.steam-hardware",
    claims={"steam-devices-udev-rules"},
):
    """Steam hardware udev rules configuration."""

    enable: bool = option(nix_default=False)
