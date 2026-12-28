from __future__ import annotations

import json
import lzma
import os
from typing import Any

from nix_scribe_tools.nixpkgs_data import DEFAULT_CACHE_TTL_SECONDS
from nix_scribe_tools.probe.archives import parse_deb_archive
from nix_scribe_tools.probe.cache import is_cache_fresh, write_atomic
from nix_scribe_tools.probe.models import ArchiveContents
from nix_scribe_tools.probe.providers.base import DistroProvider, ProbeContext

DEFAULT_UBUNTU_RELEASE = "noble"
UBUNTU_ARCHIVE_BASE = "http://archive.ubuntu.com/ubuntu"
UBUNTU_COMPONENTS: tuple[str, ...] = ("main", "universe")
_NOISY_SUFFIXES: tuple[str, ...] = ("-dev", "-dbg", "-dbgsym", "-doc", "-docs")


def parse_debian_packages_index(raw_text: str) -> dict[str, dict[str, str]]:
    """Parses a Debian/Ubuntu Packages file into a name -> {filename, version, source} map."""
    index: dict[str, dict[str, str]] = {}
    pkg_name: str | None = None
    version: str | None = None
    filename: str | None = None
    source: str | None = None

    def _flush() -> None:
        nonlocal pkg_name, version, filename, source
        if pkg_name and filename:
            entry: dict[str, str] = {
                "filename": filename,
                "version": version or "",
            }
            if source:
                entry["source"] = source
            index[pkg_name] = entry
        pkg_name = None
        version = None
        filename = None
        source = None

    for line in raw_text.splitlines():
        if not line.strip():
            _flush()
            continue
        if line.startswith("Package:"):
            pkg_name = line.split(":", 1)[1].strip()
        elif line.startswith("Version:"):
            version = line.split(":", 1)[1].strip()
        elif line.startswith("Filename:"):
            filename = line.split(":", 1)[1].strip()
        elif line.startswith("Source:"):
            raw_source = line.split(":", 1)[1].strip()
            source = raw_source.split("(", 1)[0].strip()
    _flush()
    return index


def _load_ubuntu_component_index(
    release: str,
    component: str,
    ctx: ProbeContext,
) -> dict[str, dict[str, str]]:
    index_path = (
        ctx.cache_dir / "_indices" / f"ubuntu-{release}-{component}-amd64-v2.json"
    )
    if is_cache_fresh(index_path, DEFAULT_CACHE_TTL_SECONDS, ctx.force_refresh):
        return json.loads(index_path.read_text(encoding="utf-8"))

    url = f"{UBUNTU_ARCHIVE_BASE}/dists/{release}/{component}/binary-amd64/Packages.xz"
    raw_xz = ctx.fetch_bytes(url, f"Ubuntu {release}/{component} index")
    ctx.progress.set_status(f"Indexing Ubuntu {release}/{component} packages...")
    text = lzma.decompress(raw_xz).decode("utf-8", errors="replace")
    parsed = parse_debian_packages_index(text)
    write_atomic(index_path, json.dumps(parsed).encode("utf-8"))
    return parsed


def _find_packages_for_source(
    indices: list[dict[str, dict[str, str]]],
    source_name: str,
    *,
    exclude: str | None = None,
) -> list[str]:
    matches: set[str] = set()
    for index in indices:
        for pkg_name, meta in index.items():
            if pkg_name == exclude:
                continue
            pkg_source = meta.get("source") or pkg_name
            if pkg_source == source_name and not pkg_name.endswith(_NOISY_SUFFIXES):
                matches.add(pkg_name)
    return sorted(matches)


class UbuntuProvider(DistroProvider):
    """Fetches and inspects .deb packages from archive.ubuntu.com."""

    name = "ubuntu"
    pkgmap_repo = "ubuntu"
    default_enabled = True

    def cache_scope(self, options: dict[str, Any]) -> str | None:
        return str(options.get("ubuntu_release") or DEFAULT_UBUNTU_RELEASE)

    def fetch_and_parse(
        self,
        package: str,
        ctx: ProbeContext,
    ) -> tuple[str | None, ArchiveContents]:
        release = str(ctx.options.get("ubuntu_release") or DEFAULT_UBUNTU_RELEASE)
        loaded_indices: list[dict[str, dict[str, str]]] = []
        for component in UBUNTU_COMPONENTS:
            index = _load_ubuntu_component_index(release, component, ctx)
            loaded_indices.append(index)
            entry = index.get(package)
            if entry is None:
                continue
            rel_path = entry["filename"]
            url = f"{UBUNTU_ARCHIVE_BASE}/{rel_path.lstrip('/')}"
            data = ctx.fetch_bytes(url, f"Ubuntu {os.path.basename(rel_path)}")
            ctx.progress.set_status(f"Parsing Ubuntu {package} archive...")
            version = entry.get("version") or None
            contents = parse_deb_archive(data)
            source_name = entry.get("source") or package
            contents.related_packages = _find_packages_for_source(
                loaded_indices, source_name, exclude=package
            )
            return version, contents

        source_bins = _find_packages_for_source(loaded_indices, package)
        if source_bins:
            preview = ", ".join(source_bins[:15])
            if len(source_bins) > 15:
                preview += f", ... (+{len(source_bins) - 15} more)"
            raise LookupError(
                f"'{package}' is an Ubuntu source package (not a binary .deb). "
                f"Binary packages: {preview} (pass --ubuntu <pkg>)"
            )

        raise LookupError(
            f"Package '{package}' not found in Ubuntu {release} "
            f"({', '.join(UBUNTU_COMPONENTS)})"
        )
