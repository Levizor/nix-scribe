from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class PulseaudioTcp(NixModule):
    enable: bool = option()
    port: int = option()
    anonymousClients_allowAll: bool = option("anonymousClients.allowAll")
    anonymousClients_allowedIpRanges: list[str] = option(
        "anonymousClients.allowedIpRanges"
    )


class Pulseaudio(
    NixModule,
    prefix="services.pulseaudio",
    claims={"pulseaudio"},
):
    """PulseAudio sound server configuration."""

    enable: bool = option()
    systemWide: bool = option()
    support32Bit: bool = option()
    daemon_config: dict[str, Any] = option("daemon.config")
    daemon_logLevel: str = option("daemon.logLevel")
    extraClientConf: str = option()
    tcp: PulseaudioTcp = option()
    zeroconf_discovery_enable: bool = option("zeroconf.discovery.enable")
    zeroconf_publish_enable: bool = option("zeroconf.publish.enable")
