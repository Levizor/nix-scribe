from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

HttpGet = Callable[[str], bytes]

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "services",
    "programs",
    "hardware",
    "networking",
    "security",
    "virtualisation",
)
USER_AGENT = "nix-scribe-rank"


@dataclass(frozen=True)
class ModuleCandidate:
    """An unimplemented NixOS module candidate discovered from options.json."""

    prefix: str
    category: str
    leaf_name: str
    package_name: str
    package_source: str
    option_count: int
    has_settings: bool


@dataclass
class RankedModule:
    """A scored module candidate annotated with cross-distro and popularity signals."""

    prefix: str
    category: str
    package_name: str
    package_source: str
    option_count: int
    has_settings: bool
    debian_package: str | None = None
    arch_package: str | None = None
    fedora_package: str | None = None
    distro_count: int = 0
    debian_popularity: float = 0.0
    arch_popularity: float = 0.0
    score: float = 0.0


@dataclass
class RankReport:
    """Ranked backlog report of unimplemented NixOS modules."""

    channel: str
    categories: list[str]
    total_candidates: int
    filtered_count: int
    modules: list[RankedModule] = field(default_factory=list)
