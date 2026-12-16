from nix_scribe.lib.nix_module import NixModule, option


class Tlp(NixModule, prefix="services.tlp", claims={"tlp"}):
    """TLP power management service."""

    enable: bool = option(nix_default=False)
    pd_enable: bool = option("pd.enable", claims={"tlp-pd"}, nix_default=False)
    settings: dict[str, bool | int | float | str | list[str]] = option()
