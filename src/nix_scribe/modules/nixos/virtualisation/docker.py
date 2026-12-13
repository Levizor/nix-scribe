from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Docker(NixModule, prefix="virtualisation.docker", claims={"docker"}):
    """Docker container runtime daemon configuration."""

    enable: bool = option()
    enableOnBoot: bool = option()
    listenOptions: list[str] = option()
    logDriver: str = option()
    storageDriver: str = option()
    daemon_settings: dict[str, Any] = option("daemon.settings")
