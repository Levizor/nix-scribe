from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Sysctl(NixModule, prefix="boot.kernel"):
    """Linux Kernel Sysctl Parameters Configuration."""

    sysctl: dict[str, Any] = option()
