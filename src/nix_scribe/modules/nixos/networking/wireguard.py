from nix_scribe.lib.nix_module import NixModule, option


class WireGuardPeer(NixModule):
    """A single WireGuard peer entry."""

    publicKey: str = option()
    presharedKeyFile: str = option()
    allowedIPs: list[str] = option()
    endpoint: str = option()
    persistentKeepalive: int = option()


class WireGuardInterface(NixModule):
    """A single WireGuard interface configuration."""

    ips: list[str] = option()
    privateKeyFile: str = option()
    listenPort: int = option()
    mtu: int = option()
    fwMark: str = option()
    table: str = option(nix_default="main")
    allowedIPsAsRoutes: bool = option(nix_default=True)
    metric: int = option()
    peers: list[WireGuardPeer] = option()


class WireGuard(
    NixModule,
    prefix="networking.wireguard",
    claims={"wireguard-tools"},
):
    """WireGuard VPN interface configuration."""

    enable: bool = option()
    interfaces: dict[str, WireGuardInterface] = option()
