from nix_scribe.lib.nix_module import NixModule, option


class Earlyoom(NixModule, prefix="services.earlyoom", claims={"earlyoom"}):
    """Early OOM daemon configuration."""

    enable: bool = option(nix_default=False)
    enableDebugInfo: bool = option(nix_default=False)
    enableNotifications: bool = option(nix_default=False)
    extraArgs: list[str] = option()
    freeMemKillThreshold: int = option()
    freeMemThreshold: int = option(nix_default=10)
    freeSwapKillThreshold: int = option()
    freeSwapThreshold: int = option(nix_default=10)
    reportInterval: int = option(nix_default=3600)
