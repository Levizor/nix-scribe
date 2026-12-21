from typing import Any

from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.modules.nixos.networking.firewall import PortClaim


class Kdeconnect(
    NixModule,
    prefix="programs.kdeconnect",
    claims={
        "kdePackages.kdeconnect-kde",
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
    },
):
    """KDE Connect device integration"""

    enable: bool = option(nix_default=False)
    package: Any = option(
        arguments={"pkgs"},
        claims={"gnomeExtensions.gsconnect"},
    )
