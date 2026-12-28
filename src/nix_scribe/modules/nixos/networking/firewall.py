from nix_scribe.lib.nix_module import NixModule, option


class FirewallInterface(NixModule):
    """Per-interface firewall port configuration."""

    allowedTCPPorts: list[int] = option()
    allowedTCPPortRanges: list[dict[str, int]] = option()
    allowedUDPPorts: list[int] = option()
    allowedUDPPortRanges: list[dict[str, int]] = option()


class Firewall(NixModule, prefix="networking.firewall"):
    """Stateful firewall configuration."""

    enable: bool = option(nix_default=True)
    allowedTCPPorts: list[int] = option()
    allowedTCPPortRanges: list[dict[str, int]] = option()
    allowedUDPPorts: list[int] = option()
    allowedUDPPortRanges: list[dict[str, int]] = option()
    trustedInterfaces: list[str] = option()
    interfaces: dict[str, FirewallInterface] = option()
    allowPing: bool = option(nix_default=True)
    rejectPackets: bool = option(nix_default=False)
    logRefusedPackets: bool = option(nix_default=False)
    logRefusedUnicastsOnly: bool = option(nix_default=True)
