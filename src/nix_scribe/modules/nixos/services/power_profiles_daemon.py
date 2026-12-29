from nix_scribe.lib.nix_module import NixModule, option


class PowerProfilesDaemon(NixModule, prefix="services.power-profiles-daemon"):
    """Power Profiles Daemon configuration."""

    # Claim on enable rather than the class so emitting enable = false to override
    # desktop-manager mkDefault true does not falsely claim the package.
    enable: bool = option(nix_default=False, claims={"power-profiles-daemon"})
