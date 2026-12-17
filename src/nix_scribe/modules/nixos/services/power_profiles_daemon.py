from nix_scribe.lib.nix_module import NixModule, option


class PowerProfilesDaemon(
    NixModule,
    prefix="services.power-profiles-daemon",
    claims={"power-profiles-daemon"},
):
    """Power Profiles Daemon configuration."""

    enable: bool = option(nix_default=False)
