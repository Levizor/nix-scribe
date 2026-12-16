from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class NetworkManagerWifi(NixModule):
    powersave: bool = option()
    scanRandMacAddress: bool = option(nix_default=True)
    backend: str = option(nix_default="wpa_supplicant")


class NetworkManager(
    NixModule, prefix="networking.networkmanager", claims={"networkmanager"}
):
    """NetworkManager configuration"""

    enable: bool = option(nix_default=False)
    dns: str = option(nix_default="default")
    dhcp: str = option(nix_default="internal")
    wifi: NetworkManagerWifi = option()
    settings: dict[str, Any] = option()
