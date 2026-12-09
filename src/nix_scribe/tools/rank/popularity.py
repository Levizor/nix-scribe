from __future__ import annotations

import gzip
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

from nix_scribe.lib.nixpkgs_data import DEFAULT_CACHE_TTL_SECONDS
from nix_scribe.tools.rank.models import USER_AGENT, HttpGet

DEBIAN_POPCON_URL = "https://popcon.debian.org/by_inst.gz"
ARCH_PKGSTATS_URL = "https://pkgstats.archlinux.de/api/packages"
ARCH_PKGSTATS_PAGE_SIZE = 10000


def get_rank_cache_dir() -> Path:
    """Returns the cache directory for popularity data used by nix-scribe-rank."""
    env_dir = os.environ.get("NIX_SCRIBE_CACHE_DIR")
    if env_dir:
        base = Path(env_dir)
    else:
        xdg_cache = os.environ.get("XDG_CACHE_HOME")
        base = (Path(xdg_cache) if xdg_cache else Path.home() / ".cache") / "nix-scribe"
    return base / "rank"


def _is_cache_fresh(path: Path, ttl_seconds: int, force_refresh: bool) -> bool:
    if force_refresh or not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < ttl_seconds


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, path)


def _default_http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_debian_popcon(raw_text: str) -> dict[str, float]:
    """Parses Debian popcon by_inst text into package -> normalized popularity (0-100)."""
    inst_counts: dict[str, int] = {}
    max_inst = 0

    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("-"):
            break
        parts = stripped.split()
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        pkg_name = parts[1]
        if pkg_name == "Total":
            continue
        try:
            inst = int(parts[2])
        except ValueError:
            continue
        inst_counts[pkg_name] = inst
        if inst > max_inst:
            max_inst = inst

    if max_inst <= 0:
        return {}

    return {
        name: round((inst / max_inst) * 100.0, 2) for name, inst in inst_counts.items()
    }


def load_debian_popcon(
    *,
    cache_dir: Path | None = None,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    force_refresh: bool = False,
    http_get: HttpGet = _default_http_get,
) -> dict[str, float]:
    """Loads Debian popcon popularity percentages, caching locally."""
    resolved_cache = cache_dir if cache_dir is not None else get_rank_cache_dir()
    cache_path = resolved_cache / "debian-popcon.json"
    if _is_cache_fresh(cache_path, ttl_seconds, force_refresh):
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass

    raw_gz = http_get(DEBIAN_POPCON_URL)
    raw_text = gzip.decompress(raw_gz).decode("utf-8", errors="replace")
    parsed = parse_debian_popcon(raw_text)
    _write_atomic(cache_path, json.dumps(parsed).encode("utf-8"))
    return parsed


def load_arch_pkgstats(
    *,
    cache_dir: Path | None = None,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    force_refresh: bool = False,
    http_get: HttpGet = _default_http_get,
    page_size: int = ARCH_PKGSTATS_PAGE_SIZE,
) -> dict[str, float]:
    """Loads Arch pkgstats popularity percentages (0-100), caching locally."""
    resolved_cache = cache_dir if cache_dir is not None else get_rank_cache_dir()
    cache_path = resolved_cache / "arch-pkgstats.json"
    if _is_cache_fresh(cache_path, ttl_seconds, force_refresh):
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass

    popularities: dict[str, float] = {}
    offset = 0
    while True:
        query = urllib.parse.urlencode({"limit": page_size, "offset": offset})
        payload = json.loads(http_get(f"{ARCH_PKGSTATS_URL}?{query}").decode("utf-8"))
        entries = payload.get("packagePopularities", [])
        if not entries:
            break
        for item in entries:
            name = item.get("name")
            pop = item.get("popularity")
            if isinstance(name, str) and isinstance(pop, (int, float)):
                popularities[name] = round(float(pop), 2)
        offset += len(entries)
        total = payload.get("total", 0)
        if offset >= total or len(entries) < page_size:
            break

    _write_atomic(cache_path, json.dumps(popularities).encode("utf-8"))
    return popularities
