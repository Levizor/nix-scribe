from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Thunar(
    NixModule,
    prefix="programs.thunar",
    claims={"thunar"},
):
    """Thunar, the Xfce file manager."""

    enable: bool = option(nix_default=False)
    plugins: Any = option(arguments={"pkgs"})
