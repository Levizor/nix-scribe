from nix_scribe.lib.nix_module import NixModule, option


class Sunshine(NixModule, prefix="services.sunshine", claims={"sunshine"}):
    """Sunshine game stream host configuration."""

    enable: bool = option(nix_default=False)
    autoStart: bool = option(nix_default=True)
