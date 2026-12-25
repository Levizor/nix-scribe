from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Podman(NixModule, prefix="virtualisation.podman", claims={"podman"}):
    """Podman daemonless container engine configuration."""

    enable: bool = option(nix_default=False)
    dockerCompat: bool = option(nix_default=False)
    dockerSocket_enable: bool = option("dockerSocket.enable", nix_default=False)
    defaultNetwork_settings: dict[str, Any] = option("defaultNetwork.settings")
