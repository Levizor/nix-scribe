from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Graphics(
    NixModule,
    prefix="hardware.graphics",
    claims={"mesa"},
):
    """Hardware-accelerated graphics NixOS configuration."""

    enable: bool = option(nix_default=False)
    enable32Bit: bool = option(nix_default=False)
    extraPackages: list[Any] = option(arguments={"pkgs"})
    extraPackages32: list[Any] = option(arguments={"pkgs"})
