from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class NginxUpstreamsEntry(NixModule):
    extraConfig: str = option(nix_default="")
    servers: dict[str, Any] = option()


class NginxVirtualHostsEntryListenItem(NixModule):
    addr: str = option()
    extraParameters: list[str] = option()
    port: int = option()
    proxyProtocol: bool = option(nix_default=False)
    ssl: bool = option(nix_default=False)


class NginxVirtualHostsEntryLocationsEntry(NixModule):
    alias: str = option()
    basicAuthFile: str = option()
    extraConfig: str = option(nix_default="")
    index: str = option()
    priority: int = option(nix_default=1000)
    proxyPass: str = option()
    proxyWebsockets: bool = option(nix_default=False)
    return_: str | int = option("return")
    root: str = option()
    tryFiles: str = option()
    uwsgiPass: str = option()


class NginxVirtualHostsEntry(NixModule):
    addSSL: bool = option(nix_default=False)
    basicAuthFile: str = option()
    default: bool = option(nix_default=False)
    extraConfig: str = option(nix_default="")
    http2: bool = option(nix_default=True)
    listen: list[NginxVirtualHostsEntryListenItem] = option()
    locations: dict[str, NginxVirtualHostsEntryLocationsEntry] = option()
    onlySSL: bool = option(nix_default=False)
    quic: bool = option(nix_default=False)
    rejectSSL: bool = option(nix_default=False)
    reuseport: bool = option(nix_default=False)
    root: str = option()
    serverAliases: list[str] = option()
    serverName: str = option()
    sslCertificate: str = option()
    sslCertificateKey: str = option()
    sslTrustedCertificate: str = option()


class Nginx(NixModule, prefix="services.nginx", claims={"nginx"}):
    """services.nginx configuration."""

    enable: bool = option(nix_default=False)
    appendConfig: str = option(nix_default="")
    commonHttpConfig: str = option(nix_default="")
    clientMaxBodySize: str = option(nix_default="10m")
    eventsConfig: str = option(nix_default="")
    group: str = option(nix_default="nginx")
    mapHashBucketSize: int = option()
    mapHashMaxSize: int = option()
    serverNamesHashBucketSize: int = option()
    serverNamesHashMaxSize: int = option()
    serverTokens: bool = option(nix_default=False)
    sslCiphers: str | list[str] = option(
        nix_default=[
            "ECDHE-ECDSA-AES128-GCM-SHA256",
            "ECDHE-RSA-AES128-GCM-SHA256",
            "ECDHE-ECDSA-AES256-GCM-SHA384",
            "ECDHE-RSA-AES256-GCM-SHA384",
            "ECDHE-ECDSA-CHACHA20-POLY1305",
            "ECDHE-RSA-CHACHA20-POLY1305",
        ]
    )
    sslProtocols: str = option(nix_default="TLSv1.2 TLSv1.3")
    streamConfig: str = option(nix_default="")
    typesHashMaxSize: int = option()
    upstreams: dict[str, NginxUpstreamsEntry] = option()
    user: str = option(nix_default="nginx")
    virtualHosts: dict[str, NginxVirtualHostsEntry] = option()
    workerProcesses: int | str = option(nix_default="auto")
