from __future__ import annotations

import json
import urllib.parse

from nix_scribe.tools.probe.archives import parse_arch_archive
from nix_scribe.tools.probe.models import ArchiveContents
from nix_scribe.tools.probe.providers.base import DistroProvider, ProbeContext

ARCH_SEARCH_URL = "https://archlinux.org/packages/search/json/"
ARCH_MIRROR_BASE = "https://geo.mirror.pkgbuild.com"


class ArchProvider(DistroProvider):
    """Fetches and inspects .pkg.tar.* archives from official Arch repositories."""

    name = "arch"
    pkgmap_repo = "arch"
    default_enabled = True
    fallback_provider = "aur"

    def fetch_and_parse(
        self,
        package: str,
        ctx: ProbeContext,
    ) -> tuple[str | None, ArchiveContents]:
        query = urllib.parse.urlencode({"name": package})
        raw_meta = ctx.fetch_bytes(
            f"{ARCH_SEARCH_URL}?{query}", f"Arch metadata for {package}"
        )
        payload = json.loads(raw_meta.decode("utf-8"))
        results = payload.get("results", [])
        matching = [
            item
            for item in results
            if item.get("pkgname") == package
            and item.get("arch") in ("x86_64", "any")
            and item.get("filename")
        ]
        if not matching:
            raise LookupError(
                f"Package '{package}' not found in official Arch repositories"
            )

        repo_priority = {"core": 0, "extra": 1, "multilib": 2}
        matching.sort(key=lambda r: repo_priority.get(str(r.get("repo", "")), 99))
        chosen = matching[0]
        repo = chosen["repo"]
        filename = chosen["filename"]
        pkgver = chosen.get("pkgver", "")
        pkgrel = chosen.get("pkgrel", "")
        version = f"{pkgver}-{pkgrel}" if pkgrel else pkgver

        url = f"{ARCH_MIRROR_BASE}/{repo}/os/x86_64/{urllib.parse.quote(filename, safe='')}"
        data = ctx.fetch_bytes(url, f"Arch {filename}")
        ctx.progress.set_status(f"Parsing Arch {package} archive...")
        return version or None, parse_arch_archive(data, filename)
