from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Udisks2(NixModule, prefix="services.udisks2", claims={"udisks"}):
    """UDisks2 storage management daemon configuration."""

    enable: bool = option()
    mountOnMedia: bool = option()
    settings: dict[str, Any] = option()
