from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Wireshark(
    NixModule,
    prefix="programs.wireshark",
    claims={"wireshark-cli"},
):
    """Wireshark NixOS configuration."""

    enable: bool = option(nix_default=False)
    package: Any = option(arguments={"pkgs"})
    dumpcap_enable: bool = option("dumpcap.enable", nix_default=True)
    usbmon_enable: bool = option("usbmon.enable", nix_default=False)
