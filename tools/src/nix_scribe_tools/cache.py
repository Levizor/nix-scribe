"""Shared local cache directory, freshness checks, and atomic writes for dev tools."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

DEFAULT_CACHE_TTL_SECONDS = 86400


def get_base_cache_dir() -> Path:
    """Returns the root cache directory for nix-scribe developer tools."""
    env_dir = os.environ.get("NIX_SCRIBE_CACHE_DIR")
    if env_dir:
        return Path(env_dir)
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg_cache) if xdg_cache else Path.home() / ".cache") / "nix-scribe"


def is_cache_fresh(path: Path, ttl_seconds: int, force_refresh: bool) -> bool:
    """Returns True when path exists, is not forced to refresh, and is within ttl_seconds."""
    if force_refresh or not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < ttl_seconds


def write_atomic(path: Path, data: bytes) -> None:
    """Atomically writes data to path using a sibling temp file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
