from nix_scribe.lib.nix_module import NixModule, option


class ZramSwap(NixModule, prefix="zramSwap", claims={"zram-generator"}):
    """In-memory compressed zram swap configuration."""

    enable: bool = option(nix_default=False)
    algorithm: str = option(nix_default="zstd")
    memoryMax: int = option()
    memoryPercent: int = option(nix_default=50)
    priority: int = option(nix_default=5)
    swapDevices: int = option(nix_default=1)
    writebackDevice: str = option()
