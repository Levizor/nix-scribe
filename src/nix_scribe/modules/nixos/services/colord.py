from nix_scribe.lib.nix_module import NixModule, option


class Colord(NixModule, prefix="services.colord", claims={"colord"}):
    """colord color management daemon configuration."""

    enable: bool = option(nix_default=False)
