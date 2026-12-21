from typing import Any

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.modules.nixos.networking.firewall import PortClaim


class Avahi(
    NixModule,
    prefix="services.avahi",
    claims={"avahi", PortClaim("udp", 5353)},
):
    """Avahi mDNS/DNS-SD service configuration."""

    enable: bool = option(nix_default=False)
    nssmdns4: bool = option(claims={"nssmdns"}, nix_default=False)
    nssmdns6: bool = option(claims={"nssmdns"}, nix_default=False)
    nssmdnsFull: bool = option(nix_default=False)
    wideArea: bool = option(nix_default=False)
    extraServiceFiles: dict[str, Asset | str] = option()
    settings: dict[str, Any] = option(
        nix_default={
            "publish": {
                "disable-publishing": True,
                "disable-user-service-publishing": True,
                "publish-addresses": False,
                "publish-domain": False,
                "publish-hinfo": False,
                "publish-workstation": False,
            },
            "reflector": {
                "enable-reflector": False,
            },
            "server": {
                "allow-point-to-point": False,
                "domain-name": "local",
                "use-ipv4": True,
            },
        }
    )
