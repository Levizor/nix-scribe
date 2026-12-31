from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Kdeconnect(
    NixModule,
    prefix="programs.kdeconnect",
    claims={"kdePackages.kdeconnect-kde"},
):
    """KDE Connect device integration"""

    enable: bool = option(nix_default=False)
    openFirewall: bool = option(nix_default=True)
    package: Any = option(
        arguments={"pkgs"},
        claims={"gnomeExtensions.gsconnect"},
    )
