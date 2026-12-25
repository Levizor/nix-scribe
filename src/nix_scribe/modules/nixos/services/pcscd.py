from nix_scribe.lib.nix_module import NixModule, option


class Pcscd(NixModule, prefix="services.pcscd", claims={"pcsclite"}):
    """PCSC-Lite smart card daemon configuration."""

    enable: bool = option(nix_default=False)
    extendReaderNames: str = option()
    extraArgs: list[str] = option()
    ignoreReaderNames: list[str] = option()
    readerConfigs: list[str] = option()
