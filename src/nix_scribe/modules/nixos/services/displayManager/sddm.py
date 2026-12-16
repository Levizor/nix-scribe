from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Sddm(
    NixModule,
    prefix="services.displayManager.sddm",
    claims={"kdePackages.sddm", "kdePackages.sddm-unwrapped"},
):
    """Simple Desktop Display Manager"""

    enable: bool = option(nix_default=False)
    wayland_enable: bool = option("wayland.enable", nix_default=False)
    autoNumlock: bool = option(nix_default=False)
    theme: str = option(nix_default="")
    settings: dict[str, Any] = option()
