from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nix_scribe.tools.probe.models import ArchiveContents, HttpGet
from nix_scribe.tools.probe.ui import ProbeProgress


@dataclass
class ProbeContext:
    cache_dir: Path
    force_refresh: bool = False
    options: dict[str, Any] = field(default_factory=dict)
    http_get: HttpGet | None = None
    progress: ProbeProgress = field(default_factory=ProbeProgress)

    def fetch_bytes(self, url: str, label: str, *, timeout: int = 60) -> bytes:
        if self.http_get is not None:
            return self.http_get(url)
        return self.progress.download(url, label, timeout=timeout)


class DistroProvider(ABC):
    """Base contract for distribution package repository providers."""

    name: str
    pkgmap_repo: str
    default_enabled: bool = True
    fallback_provider: str | None = None

    def cache_scope(self, options: dict[str, Any]) -> str | None:
        """Optional release/channel scope included in the per-distro cache key."""
        return None

    @abstractmethod
    def fetch_and_parse(
        self,
        package: str,
        ctx: ProbeContext,
    ) -> tuple[str | None, ArchiveContents]:
        """Fetches and parses a package from this repository, returning (version, contents)."""
