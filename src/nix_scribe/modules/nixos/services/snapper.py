from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Snapper(NixModule, prefix="services.snapper", claims={"snapper"}):
    """services.snapper configuration."""

    cleanupInterval: str = option(nix_default="1d")
    configs: dict[str, dict[str, Any]] = option()
    persistentTimer: bool = option(nix_default=False)
    snapshotInterval: str = option(nix_default="hourly")
    snapshotRootOnBoot: bool = option(nix_default=False)
