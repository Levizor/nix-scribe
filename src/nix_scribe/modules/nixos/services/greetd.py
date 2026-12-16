from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Greetd(NixModule, prefix="services.greetd", claims={"greetd"}):
    """greetd login manager daemon configuration."""

    enable: bool = option(nix_default=False)
    restart: bool = option()
    useTextGreeter: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
