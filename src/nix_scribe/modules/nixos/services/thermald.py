from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option


class Thermald(NixModule, prefix="services.thermald", claims={"thermald"}):
    """thermald temperature management daemon."""

    configFile: Asset = option()
    debug: bool = option(nix_default=False)
    enable: bool = option(nix_default=False)
    ignoreCpuidCheck: bool = option(nix_default=False)
