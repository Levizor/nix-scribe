from nix_scribe.lib.nix_module import NixModule, option


class Upower(NixModule, prefix="services.upower", claims={"upower"}):
    """UPower power management daemon configuration."""

    enable: bool = option()
    enableWattsUpPro: bool = option()
    noPollBatteries: bool = option()
    ignoreLid: bool = option()
    usePercentageForPolicy: bool = option()
    percentageLow: int = option()
    percentageCritical: int = option()
    percentageAction: int = option()
    timeLow: int = option()
    timeCritical: int = option()
    timeAction: int = option()
    allowRiskyCriticalPowerAction: bool = option()
    criticalPowerAction: str = option()
