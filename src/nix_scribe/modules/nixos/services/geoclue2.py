from nix_scribe.lib.nix_module import NixModule, option


class Geoclue2AppConfigEntry(NixModule):
    isAllowed: bool = option()
    isSystem: bool = option()
    users: list[str] = option()


class Geoclue2(NixModule, prefix="services.geoclue2", claims={"geoclue2"}):
    """GeoClue 2 location daemon configuration."""

    enable: bool = option(nix_default=False)
    appConfig: dict[str, Geoclue2AppConfigEntry] = option()
    enable3G: bool = option(nix_default=True)
    enableCDMA: bool = option(nix_default=True)
    enableDemoAgent: bool = option(nix_default=True)
    enableModemGPS: bool = option(nix_default=True)
    enableNmea: bool = option(nix_default=True)
    enableStatic: bool = option(nix_default=False)
    enableWifi: bool = option(nix_default=True)
    geoProviderUrl: str = option(nix_default="https://api.beacondb.net/v1/geolocate")
    staticAccuracy: int | float = option()
    staticAltitude: int | float = option()
    staticLatitude: int | float = option()
    staticLongitude: int | float = option()
    submissionNick: str = option(nix_default="geoclue")
    submissionUrl: str = option(nix_default="https://api.beacondb.net/v2/geosubmit")
    submitData: bool = option(nix_default=False)
    whitelistedAgents: list[str] = option(
        nix_default=["gnome-shell", "io.elementary.desktop.agent-geoclue2"]
    )
