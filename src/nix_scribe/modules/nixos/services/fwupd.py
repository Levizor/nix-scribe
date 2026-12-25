from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Fwupd(NixModule, prefix="services.fwupd", claims={"fwupd"}):
    """fwupd firmware update daemon configuration."""

    enable: bool = option(nix_default=False)
    daemonSettings: dict[str, Any] = option()
    uefiCapsuleSettings: dict[str, Any] = option()
