from nix_scribe.lib.nix_module import NixModule, option


class Time(NixModule, prefix="time", claims={"tzdata"}):
    """System time zone and hardware clock configuration."""

    timeZone: str = option()
    hardwareClockInLocalTime: bool = option(nix_default=False)
