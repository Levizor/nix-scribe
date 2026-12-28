from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

HttpGet = Callable[[str], bytes]

DEFAULT_MAX_PREVIEW_LINES = 80
DEFAULT_MAX_PREVIEW_BYTES = 4096
DEFAULT_MAX_SCRIPT_LINES = 80
DEFAULT_MAX_SCRIPT_BYTES = 4096
DEFAULT_MAX_RECIPE_LINES = 100
DEFAULT_MAX_RECIPE_BYTES = 4096
USER_AGENT = "nix-scribe-probe"


@dataclass
class SystemdUnit:
    name: str
    path: str
    aliases: list[str] = field(default_factory=list)


@dataclass
class ConfigPreview:
    path: str
    content: str
    truncated: bool = False


@dataclass
class ArchiveContents:
    files: dict[str, bytes] = field(default_factory=dict)
    dirs: list[str] = field(default_factory=list)
    symlinks: dict[str, str] = field(default_factory=dict)
    declared_paths: list[str] = field(default_factory=list)
    ghost_files: list[str] = field(default_factory=list)
    install_script: str | None = None
    recipe_text: str | None = None
    depends: list[str] = field(default_factory=list)
    related_packages: list[str] = field(default_factory=list)
    source_type: str = "archive"


@dataclass
class DistroProbeResult:
    distro: str
    package: str | None
    version: str | None = None
    resolution_source: str = "pkgmap"
    source_type: str = "archive"
    etc_files: list[str] = field(default_factory=list)
    etc_dirs: list[str] = field(default_factory=list)
    systemd_units: list[SystemdUnit] = field(default_factory=list)
    binaries: list[str] = field(default_factory=list)
    config_previews: list[ConfigPreview] = field(default_factory=list)
    script_etc_hints: list[str] = field(default_factory=list)
    install_script_preview: str | None = None
    recipe_preview: str | None = None
    depends: list[str] = field(default_factory=list)
    related_packages: list[str] = field(default_factory=list)
    is_metapackage: bool = False
    from_cache: bool = False
    error: str | None = None


@dataclass
class ProbeReport:
    nix_package: str
    results: list[DistroProbeResult] = field(default_factory=list)


def format_truncated_list(items: list[str], *, limit: int = 15) -> str:
    """Formats a comma-separated list, appending a remainder count past limit."""
    preview = ", ".join(items[:limit])
    if len(items) > limit:
        return f"{preview}, ... (+{len(items) - limit} more)"
    return preview
