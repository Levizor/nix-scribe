from nix_scribe.lib.nix_module import NixModule, option


class ZramSwap(NixModule, prefix="zramSwap", claims={"zram-generator"}):
    """In-memory compressed zram swap configuration."""

    enable: bool = option()
    algorithm: str = option()
    memoryMax: int = option()
    memoryPercent: int = option()
    priority: int = option()
    swapDevices: int = option()
    writebackDevice: str = option()
