from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class PlasmaLoginManager(
    NixModule,
    prefix="services.displayManager.plasma-login-manager",
    claims={"kdePackages.plasma-login-manager"},
):
    """Plasma Login Manager (Greeter)"""

    enable: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
    defaultSession: str = option("services.displayManager.defaultSession", root=True)
