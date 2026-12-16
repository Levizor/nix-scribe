from nix_scribe.lib.nix_module import NixModule, option


class Chrony(NixModule, prefix="services.chrony", claims={"chrony"}):
    """Chrony NTP time synchronization service."""

    enable: bool = option(nix_default=False)
    servers: list[str] = option()
    serverOption: str = option(nix_default="iburst")
    enableNTS: bool = option(nix_default=False)
    enableRTCTrimming: bool = option(nix_default=True)
    autotrimThreshold: int = option(nix_default=30)
    directory: str = option(nix_default="/var/lib/chrony")
    initstepslew_enabled: bool = option("initstepslew.enabled", nix_default=False)
    initstepslew_threshold: float | int = option(
        "initstepslew.threshold", nix_default=1000
    )
    extraConfig: str = option(nix_default="")
    extraFlags: list[str] = option()
