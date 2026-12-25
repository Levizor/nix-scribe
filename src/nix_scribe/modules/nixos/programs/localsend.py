from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.modules.nixos.networking.firewall import PortClaim


class Localsend(
    NixModule,
    prefix="programs.localsend",
    claims={
        "localsend",
        PortClaim("tcp", 53317),
        PortClaim("udp", 53317),
    },
):
    """LocalSend local network file sharing."""

    enable: bool = option(nix_default=False)
