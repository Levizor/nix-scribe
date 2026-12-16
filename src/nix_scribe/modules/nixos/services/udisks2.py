from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Udisks2(NixModule, prefix="services.udisks2", claims={"udisks"}):
    """UDisks2 storage management daemon configuration."""

    enable: bool = option(nix_default=False)
    mountOnMedia: bool = option(nix_default=False)
    settings: dict[str, Any] = option(
        nix_default={
            "udisks2.conf": {
                "defaults": {"encryption": "luks2"},
                "udisks2": {
                    "modules": ["*"],
                    "modules_load_preference": "ondemand",
                },
            }
        }
    )
