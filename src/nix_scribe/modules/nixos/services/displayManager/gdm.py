from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Gdm(NixModule, prefix="services.displayManager.gdm", claims={"gdm"}):
    """Gnome display manager"""

    enable: bool = option(nix_default=False)
    autoLogin_delay: int = option("autoLogin.delay", nix_default=0)
    debug: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
