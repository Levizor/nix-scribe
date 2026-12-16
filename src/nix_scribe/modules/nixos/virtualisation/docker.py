from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Docker(NixModule, prefix="virtualisation.docker", claims={"docker"}):
    """Docker container runtime daemon configuration."""

    enable: bool = option(nix_default=False)
    enableOnBoot: bool = option(nix_default=True)
    listenOptions: list[str] = option(nix_default=["/run/docker.sock"])
    logDriver: str = option(nix_default="journald")
    storageDriver: str = option()
    daemon_settings: dict[str, Any] = option("daemon.settings")
