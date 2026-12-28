from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from nix_scribe_tools.nixpkgs_data import DEFAULT_CACHE_TTL_SECONDS
from nix_scribe_tools.probe.archives import parse_rpm_archive
from nix_scribe_tools.probe.cache import is_cache_fresh, write_atomic
from nix_scribe_tools.probe.compression import compression_from_name, decompress_payload
from nix_scribe_tools.probe.models import ArchiveContents
from nix_scribe_tools.probe.providers.base import DistroProvider, ProbeContext

FEDORA_RELEASES_BASE = "https://dl.fedoraproject.org/pub/fedora/linux/releases"
_FEDORA_RELEASE_LINK_RE = re.compile(r'href="(\d+)/"')
_RPM_NOISY_SUFFIXES: tuple[str, ...] = (
    "-devel",
    "-debuginfo",
    "-debugsource",
    "-doc",
    "-docs",
)


def _srpm_base_name(sourcerpm: str) -> str:
    # Format: <name>-<version>-<release>.src.rpm
    if sourcerpm.endswith(".src.rpm"):
        stem = sourcerpm[: -len(".src.rpm")]
        parts = stem.rsplit("-", 2)
        if len(parts) == 3:
            return parts[0]
    return sourcerpm


def discover_latest_fedora_release(ctx: ProbeContext) -> str:
    """Discovers the latest stable Fedora release number from dl.fedoraproject.org."""
    cache_path = ctx.cache_dir / "_indices" / "fedora-latest-release.txt"
    if is_cache_fresh(cache_path, DEFAULT_CACHE_TTL_SECONDS, ctx.force_refresh):
        cached = cache_path.read_text(encoding="utf-8").strip()
        if cached:
            return cached

    html = ctx.fetch_bytes(
        f"{FEDORA_RELEASES_BASE}/", "Discovering latest Fedora release"
    ).decode("utf-8", errors="replace")
    versions = sorted({int(m) for m in _FEDORA_RELEASE_LINK_RE.findall(html)})
    if not versions:
        raise RuntimeError("Could not determine latest Fedora release version")
    latest = str(versions[-1])
    write_atomic(cache_path, latest.encode("utf-8"))
    return latest


def parse_fedora_repomd_primary_db(repomd_xml: bytes) -> str:
    """Extracts the primary_db location href from Fedora repomd.xml."""
    root = ET.fromstring(repomd_xml)
    ns = {"r": "http://linux.duke.edu/metadata/repo"}
    for data_el in root.findall("r:data", ns):
        if data_el.attrib.get("type") == "primary_db":
            loc = data_el.find("r:location", ns)
            if loc is not None and "href" in loc.attrib:
                return loc.attrib["href"]
    raise RuntimeError("Fedora repomd.xml does not contain a primary_db entry")


def _load_fedora_primary_db(release: str, ctx: ProbeContext) -> Path:
    db_path = ctx.cache_dir / "_indices" / f"fedora-{release}-x86_64-primary.sqlite"
    if is_cache_fresh(db_path, DEFAULT_CACHE_TTL_SECONDS, ctx.force_refresh):
        return db_path

    base_url = f"{FEDORA_RELEASES_BASE}/{release}/Everything/x86_64/os"
    repomd = ctx.fetch_bytes(
        f"{base_url}/repodata/repomd.xml", f"Fedora {release} repomd.xml"
    )
    href = parse_fedora_repomd_primary_db(repomd)
    compressed_db = ctx.fetch_bytes(
        f"{base_url}/{href.lstrip('/')}",
        f"Fedora {release} primary_db",
        timeout=120,
    )
    ctx.progress.set_status(f"Decompressing Fedora {release} primary_db...")
    raw_db = decompress_payload(compressed_db, compression_from_name(href))
    write_atomic(db_path, raw_db)
    return db_path


class FedoraProvider(DistroProvider):
    """Fetches and inspects .rpm packages from Fedora's Everything repository."""

    name = "fedora"
    pkgmap_repo = "fedora"
    default_enabled = True

    def cache_scope(self, options: dict[str, Any]) -> str | None:
        raw_rel = options.get("fedora_release")
        return str(raw_rel) if raw_rel else "latest"

    def fetch_and_parse(
        self,
        package: str,
        ctx: ProbeContext,
    ) -> tuple[str | None, ArchiveContents]:
        raw_rel = ctx.options.get("fedora_release")
        release = str(raw_rel) if raw_rel else discover_latest_fedora_release(ctx)
        db_path = _load_fedora_primary_db(release, ctx)
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            cols = {
                r[1] for r in conn.execute("PRAGMA table_info(packages)").fetchall()
            }
            has_srpm = "rpm_sourcerpm" in cols
            select_cols = (
                "location_href, version, release, rpm_sourcerpm"
                if has_srpm
                else "location_href, version, release, NULL"
            )
            row = conn.execute(
                f"""
                SELECT {select_cols}
                FROM packages
                WHERE name = ?
                ORDER BY CASE arch WHEN 'x86_64' THEN 0 WHEN 'noarch' THEN 1 ELSE 2 END
                LIMIT 1
                """,
                (package,),
            ).fetchone()
            if row is None:
                if has_srpm:
                    srpm_rows = conn.execute(
                        """
                        SELECT DISTINCT name, rpm_sourcerpm
                        FROM packages
                        WHERE rpm_sourcerpm LIKE ?
                        ORDER BY name
                        """,
                        (f"{package}-%.src.rpm",),
                    ).fetchall()
                    source_bins = [
                        name
                        for name, srpm in srpm_rows
                        if srpm
                        and _srpm_base_name(srpm) == package
                        and not name.endswith(_RPM_NOISY_SUFFIXES)
                    ]
                    if source_bins:
                        preview = ", ".join(source_bins[:15])
                        if len(source_bins) > 15:
                            preview += f", ... (+{len(source_bins) - 15} more)"
                        raise LookupError(
                            f"'{package}' is a Fedora source RPM (not a binary package). "
                            f"Binary packages: {preview} (pass --fedora <pkg>)"
                        )
                raise LookupError(
                    f"Package '{package}' not found in Fedora {release} Everything"
                )

            location_href, version, pkg_release, sourcerpm = row
            related: list[str] = []
            if has_srpm and sourcerpm:
                sib_rows = conn.execute(
                    """
                    SELECT DISTINCT name
                    FROM packages
                    WHERE rpm_sourcerpm = ? AND name != ?
                    ORDER BY name
                    """,
                    (sourcerpm, package),
                ).fetchall()
                related = [
                    r[0] for r in sib_rows if not r[0].endswith(_RPM_NOISY_SUFFIXES)
                ]

        base_url = f"{FEDORA_RELEASES_BASE}/{release}/Everything/x86_64/os"
        url = f"{base_url}/{location_href.lstrip('/')}"
        data = ctx.fetch_bytes(url, f"Fedora {os.path.basename(location_href)}")
        ctx.progress.set_status(f"Parsing Fedora {package} archive...")
        full_version = f"{version}-{pkg_release}" if pkg_release else str(version)
        contents = parse_rpm_archive(data)
        contents.related_packages = related
        return full_version or None, contents
