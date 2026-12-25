from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Smartd(
    NixModule,
    prefix="services.smartd",
    claims={"smartmontools"},
):
    """S.M.A.R.T. disk monitoring daemon (smartd) configuration."""

    enable: bool = option(nix_default=False)
    autodetect: bool = option(nix_default=True)
    devices: list[dict[str, Any]] = option(nix_default=[])
    defaults_monitored: str = option("defaults.monitored", nix_default="-a")
    defaults_autodetected: str = option("defaults.autodetected")
