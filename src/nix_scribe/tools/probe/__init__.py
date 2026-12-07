from __future__ import annotations

from nix_scribe.tools.probe.analyzer import analyze_archive, extract_systemd_aliases
from nix_scribe.tools.probe.archives import (
    normalize_archive_path,
    parse_arch_archive,
    parse_deb_archive,
    parse_rpm_archive,
)
from nix_scribe.tools.probe.cli import app, format_probe_json, format_probe_text
from nix_scribe.tools.probe.models import (
    ArchiveContents,
    ConfigPreview,
    DistroProbeResult,
    ProbeReport,
    SystemdUnit,
)
from nix_scribe.tools.probe.providers import (
    DEFAULT_REGISTRY,
    DistroProvider,
    ProbeContext,
    ProviderRegistry,
)
from nix_scribe.tools.probe.providers.aur import parse_aur_snapshot
from nix_scribe.tools.probe.runner import (
    probe_distro_package,
    probe_package,
    resolve_distro_packages,
)

__all__ = [
    "DEFAULT_REGISTRY",
    "ArchiveContents",
    "ConfigPreview",
    "DistroProbeResult",
    "DistroProvider",
    "ProbeContext",
    "ProbeReport",
    "ProviderRegistry",
    "SystemdUnit",
    "analyze_archive",
    "app",
    "extract_systemd_aliases",
    "format_probe_json",
    "format_probe_text",
    "normalize_archive_path",
    "parse_arch_archive",
    "parse_aur_snapshot",
    "parse_deb_archive",
    "parse_rpm_archive",
    "probe_distro_package",
    "probe_package",
    "resolve_distro_packages",
]
