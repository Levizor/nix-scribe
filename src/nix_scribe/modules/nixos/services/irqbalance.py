from nix_scribe.lib.nix_module import NixModule, option


class Irqbalance(NixModule, prefix="services.irqbalance", claims={"irqbalance"}):
    """irqbalance daemon configuration."""

    enable: bool = option(nix_default=False)
