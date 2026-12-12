from typing import Any

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option


class Avahi(NixModule, prefix="services.avahi", claims={"avahi"}):
    """Avahi mDNS/DNS-SD service configuration."""

    enable: bool = option()
    nssmdns4: bool = option(claims={"nssmdns"})
    nssmdns6: bool = option(claims={"nssmdns"})
    nssmdnsFull: bool = option()
    wideArea: bool = option()
    extraServiceFiles: dict[str, Asset | str] = option()
    settings: dict[str, Any] = option()
