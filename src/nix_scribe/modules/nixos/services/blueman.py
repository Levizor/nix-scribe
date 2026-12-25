from nix_scribe.lib.nix_module import NixModule, option


class Blueman(
    NixModule,
    prefix="services.blueman",
    claims={"blueman"},
):
    """Blueman Bluetooth manager NixOS configuration."""

    enable: bool = option(nix_default=False)
