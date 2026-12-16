from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class PulseaudioTcp(NixModule):
    enable: bool = option(nix_default=False)
    port: int = option()
    anonymousClients_allowAll: bool = option(
        "anonymousClients.allowAll", nix_default=False
    )
    anonymousClients_allowedIpRanges: list[str] = option(
        "anonymousClients.allowedIpRanges"
    )


class Pulseaudio(
    NixModule,
    prefix="services.pulseaudio",
    claims={"pulseaudio"},
):
    """PulseAudio sound server configuration."""

    enable: bool = option(nix_default=False)
    systemWide: bool = option(nix_default=False)
    support32Bit: bool = option(nix_default=False)
    daemon_config: dict[str, Any] = option("daemon.config")
    daemon_logLevel: str = option("daemon.logLevel", nix_default="notice")
    extraClientConf: str = option(nix_default="")
    tcp: PulseaudioTcp = option()
    zeroconf_discovery_enable: bool = option(
        "zeroconf.discovery.enable", nix_default=False
    )
    zeroconf_publish_enable: bool = option("zeroconf.publish.enable", nix_default=False)
