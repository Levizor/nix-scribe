from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class FprintdTod(NixModule):
    """Touch OEM Drivers (TOD) configuration for fprintd."""

    enable: bool = option(nix_default=False)
    driver: Any = option(arguments={"pkgs"})


class Fprintd(
    NixModule,
    prefix="services.fprintd",
    claims={"fprintd"},
):
    """fprintd fingerprint authentication daemon configuration."""

    enable: bool = option(nix_default=False)
    tod: FprintdTod = option()
