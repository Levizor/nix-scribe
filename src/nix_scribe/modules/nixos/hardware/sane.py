from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Sane(
    NixModule,
    prefix="hardware.sane",
    claims={"sane-backends"},
):
    """SANE scanner support configuration."""

    enable: bool = option(nix_default=False)
    extraBackends: list[Any] = option(arguments={"pkgs"})
    netConf: str = option(nix_default="")
