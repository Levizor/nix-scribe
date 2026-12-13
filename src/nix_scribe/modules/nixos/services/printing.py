from nix_scribe.lib.nix_module import NixModule, option


class Printing(NixModule, prefix="services.printing", claims={"cups"}):
    """CUPS printing service configuration."""

    enable: bool = option()
    startWhenNeeded: bool = option()
    listenAddresses: list[str] = option()
    allowFrom: list[str] = option()
    defaultShared: bool = option()
    browsing: bool = option()
    webInterface: bool = option()
    logLevel: str = option()
    tempDir: str = option()
    browsed_enable: bool = option("browsed.enable", claims={"cups-browsed"})
    browsedConf: str = option()
    clientConf: str = option()
    snmpConf: str = option()
