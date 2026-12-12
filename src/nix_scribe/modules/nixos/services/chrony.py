from nix_scribe.lib.nix_module import NixModule, option


class Chrony(NixModule, prefix="services.chrony", claims={"chrony"}):
    """Chrony NTP time synchronization service."""

    enable: bool = option()
    servers: list[str] = option()
    serverOption: str = option()
    enableNTS: bool = option()
    enableRTCTrimming: bool = option()
    autotrimThreshold: int = option()
    directory: str = option()
    initstepslew_enabled: bool = option("initstepslew.enabled")
    initstepslew_threshold: float | int = option("initstepslew.threshold")
    extraConfig: str = option()
    extraFlags: list[str] = option()
