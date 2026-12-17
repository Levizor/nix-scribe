from nix_scribe.lib.nix_module import NixModule, option


class Fstrim(NixModule, prefix="services.fstrim"):
    """Periodic SSD TRIM timer configuration."""

    enable: bool = option(nix_default=True)
    interval: str = option(nix_default="weekly")
