from dataclasses import dataclass
from typing import Any

from nix_scribe.lib.claims import Claim
from nix_scribe.lib.nix_module import NixModule, option


@dataclass(frozen=True, slots=True)
class SysctlClaim(Claim):
    """Claims a kernel sysctl key managed by a higher-level NixOS module."""

    key: str


class Sysctl(NixModule, prefix="boot.kernel"):
    """Linux Kernel Sysctl Parameters Configuration."""

    sysctl: dict[str, Any] = option()
