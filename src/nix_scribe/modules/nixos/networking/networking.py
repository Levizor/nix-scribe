from nix_scribe.lib.nix_module import NixModule, option


class Networking(NixModule, prefix="networking"):
    """Basic networking configuration"""

    hostName: str = option()
    enableIPv6: bool = option(nix_default=True)
    hosts: dict[str, list[str]] = option()
    nameservers: list[str] = option()
    search: list[str] = option()
    domain: str = option()
    useDHCP: bool = option(claims={"dhcpcd"}, nix_default=True)
    useNetworkd: bool = option(nix_default=False)
    timeServers: list[str] = option(
        nix_default=[
            "0.nixos.pool.ntp.org",
            "1.nixos.pool.ntp.org",
            "2.nixos.pool.ntp.org",
            "3.nixos.pool.ntp.org",
        ]
    )
