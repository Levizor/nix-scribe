from nix_scribe.lib.nix_module import NixModule, option


class Upower(NixModule, prefix="services.upower", claims={"upower"}):
    """UPower power management daemon configuration."""

    enable: bool = option(nix_default=False)
    enableWattsUpPro: bool = option(nix_default=False)
    noPollBatteries: bool = option(nix_default=False)
    ignoreLid: bool = option(nix_default=False)
    usePercentageForPolicy: bool = option(nix_default=True)
    percentageLow: int = option(nix_default=20)
    percentageCritical: int = option(nix_default=5)
    percentageAction: int = option(nix_default=2)
    timeLow: int = option(nix_default=1200)
    timeCritical: int = option(nix_default=300)
    timeAction: int = option(nix_default=120)
    allowRiskyCriticalPowerAction: bool = option(nix_default=False)
    criticalPowerAction: str = option(nix_default="HybridSleep")
