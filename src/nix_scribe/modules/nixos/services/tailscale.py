from nix_scribe.lib.nix_module import NixModule, option


class Tailscale(NixModule, prefix="services.tailscale", claims={"tailscale"}):
    """Tailscale VPN client daemon."""

    enable: bool = option(nix_default=False)
    port: int = option(nix_default=41641)
    interfaceName: str = option(nix_default="tailscale0")
    permitCertUid: str = option()
    disableTaildrop: bool = option(nix_default=False)
    disableUpstreamLogging: bool = option(nix_default=False)
    extraDaemonFlags: list[str] = option()
