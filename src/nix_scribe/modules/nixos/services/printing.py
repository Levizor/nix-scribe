from nix_scribe.lib.nix_module import NixModule, option


class Printing(NixModule, prefix="services.printing", claims={"cups"}):
    """CUPS printing service configuration."""

    enable: bool = option(nix_default=False)
    startWhenNeeded: bool = option(nix_default=True)
    listenAddresses: list[str] = option(nix_default=["localhost:631"])
    allowFrom: list[str] = option(nix_default=["localhost"])
    defaultShared: bool = option(nix_default=False)
    browsing: bool = option(nix_default=False)
    webInterface: bool = option(nix_default=True)
    logLevel: str = option(nix_default="info")
    tempDir: str = option(nix_default="/tmp")
    browsed_enable: bool = option("browsed.enable", claims={"cups-browsed"})
    browsedConf: str = option(nix_default="")
    clientConf: str = option(nix_default="")
    snmpConf: str = option(nix_default="Address @LOCAL\n")
