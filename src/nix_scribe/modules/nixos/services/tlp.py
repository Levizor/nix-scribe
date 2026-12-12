from nix_scribe.lib.nix_module import NixModule, option


class Tlp(NixModule, prefix="services.tlp", claims={"tlp"}):
    """TLP power management service."""

    enable: bool = option()
    pd_enable: bool = option("pd.enable", claims={"tlp-pd"})
    settings: dict[str, bool | int | float | str | list[str]] = option()
