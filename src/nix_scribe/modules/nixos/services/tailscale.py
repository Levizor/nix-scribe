from nix_scribe.lib.nix_module import NixModule, option


class Tailscale(NixModule, prefix="services.tailscale", claims={"tailscale"}):
    """Tailscale VPN client daemon."""

    enable: bool = option()
    port: int = option()
    interfaceName: str = option()
    permitCertUid: str = option()
    disableTaildrop: bool = option()
    disableUpstreamLogging: bool = option()
    extraDaemonFlags: list[str] = option()
