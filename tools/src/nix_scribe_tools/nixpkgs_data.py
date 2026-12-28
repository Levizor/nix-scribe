from __future__ import annotations

import json
import math
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from nix_scribe_tools.nix_literal import NixLiteral, parse_nix_literal

DEFAULT_CHANNEL = "nixos-unstable"
DEFAULT_CACHE_TTL_SECONDS = 86400
ARTIFACT_URL_TEMPLATE = "https://channels.nixos.org/{channel}/{artifact}.json.br"

NIX_PACKAGE_SET_ALIASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^python3\d+Packages\."), "python3Packages."),
    (re.compile(r"^perl5\d*Packages\."), "perlPackages."),
    (re.compile(r"^php\d+Extensions\."), "phpExtensions."),
    (re.compile(r"^rubyPackages_\d+_\d+\."), "rubyPackages."),
)


def normalize_nix_package_set(attr_path: str) -> str:
    """Collapse versioned nixpkgs interpreter package-set prefixes to unversioned aliases."""
    for pattern, replacement in NIX_PACKAGE_SET_ALIASES:
        updated = pattern.sub(replacement, attr_path, count=1)
        if updated != attr_path:
            return updated
    return attr_path


def get_cache_dir(channel: str = DEFAULT_CHANNEL) -> Path:
    """Returns the cache directory for downloaded nixpkgs artifacts."""
    env_dir = os.environ.get("NIX_SCRIBE_CACHE_DIR")
    if env_dir:
        base = Path(env_dir)
    else:
        xdg_cache = os.environ.get("XDG_CACHE_HOME")
        base = (Path(xdg_cache) if xdg_cache else Path.home() / ".cache") / "nix-scribe"
    return base / "nixpkgs" / channel


def _is_cache_fresh(path: Path, ttl_seconds: int, force_refresh: bool) -> bool:
    if force_refresh or not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < ttl_seconds


def _write_atomic(path: Path, data: bytes) -> None:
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


def _download_brotli(artifact: str, channel: str) -> bytes:
    """Downloads and decompresses a Brotli-compressed JSON artifact from channels.nixos.org."""
    import brotli

    url = ARTIFACT_URL_TEMPLATE.format(channel=channel, artifact=artifact)
    req = urllib.request.Request(url, headers={"User-Agent": "nix-scribe"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return brotli.decompress(resp.read())


def _has_nix_store_path(value: Any) -> bool:
    if isinstance(value, str):
        return "/nix/store/" in value
    if isinstance(value, list):
        return any(_has_nix_store_path(item) for item in value)
    return False


def extract_option_default(meta: dict[str, Any]) -> NixLiteral | None:
    """Extracts a static NixOS default value from an options.json metadata dict.

    Returns ``None`` when the option uses ``defaultText``, has no ``default``,
    or evaluates to a dynamic/non-literal/empty-collection value.
    """
    if "defaultText" in meta or "default" not in meta:
        return None

    raw = meta["default"]
    if raw is None:
        return None

    if isinstance(raw, dict):
        if raw.get("_type") == "literalMD":
            return None
        text = raw.get("text")
        if isinstance(text, str):
            return parse_nix_literal(text)
        return None

    if isinstance(raw, str):
        return parse_nix_literal(raw)

    if isinstance(raw, (bool, int)):
        return raw

    if isinstance(raw, float):
        return raw if math.isfinite(raw) else None

    if isinstance(raw, list):
        if not raw:
            return None
        if not all(
            isinstance(item, (bool, int, float, str))
            and (not isinstance(item, float) or math.isfinite(item))
            for item in raw
        ):
            return None
        if _has_nix_store_path(raw):
            return None
        return list(raw)

    return None


class NixpkgsOptionsIndex:
    """Lookup index over NixOS options.json."""

    def __init__(self, options: dict[str, dict[str, Any]]) -> None:
        self._options = options
        self._submodules = {
            k for k, v in options.items() if v.get("type") == "submodule"
        }

    @classmethod
    def from_channel(
        cls,
        channel: str = DEFAULT_CHANNEL,
        *,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        force_refresh: bool = False,
    ) -> NixpkgsOptionsIndex:
        cache_path = get_cache_dir(channel) / "options.json"
        if _is_cache_fresh(cache_path, ttl_seconds, force_refresh):
            return cls(json.loads(cache_path.read_bytes()))

        raw_json = _download_brotli("options", channel)
        data = json.loads(raw_json)
        _write_atomic(cache_path, raw_json)
        return cls(data)

    def has_option(self, path: str) -> bool:
        """Checks whether a NixOS option path exists in options.json."""
        return self.get(path) is not None

    def get(self, path: str) -> dict[str, Any] | None:
        """Returns raw option metadata if present, resolving submodule fallbacks."""
        if path in self._options:
            return self._options[path]

        idx = path.rfind(".")
        while idx != -1:
            if path[:idx] in self._submodules and path[idx + 1 :] in self._options:
                return self._options[path[idx + 1 :]]
            idx = path.rfind(".", 0, idx)

        return None

    def by_prefix(self, prefix: str) -> dict[str, dict[str, Any]]:
        """Returns all options equal to or nested under the given prefix."""
        dot_prefix = f"{prefix}."
        return {
            k: v
            for k, v in self._options.items()
            if k == prefix or k.startswith(dot_prefix)
        }

    def __len__(self) -> int:
        return len(self._options)


class NixpkgsPackagesIndex:
    """Lookup index over Nixpkgs package attribute names."""

    def __init__(self, packages: dict[str, Any] | set[str]) -> None:
        self._packages = set(packages)
        # packages.json omits dontRecurseIntoAttrs aliases like python3Packages.*
        self._normalized_aliases = {
            normalized
            for attr in self._packages
            if (normalized := normalize_nix_package_set(attr)) != attr
        }

    @classmethod
    def from_channel(
        cls,
        channel: str = DEFAULT_CHANNEL,
        *,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        force_refresh: bool = False,
    ) -> NixpkgsPackagesIndex:
        cache_path = get_cache_dir(channel) / "packages.txt"
        if _is_cache_fresh(cache_path, ttl_seconds, force_refresh):
            names = cache_path.read_text(encoding="utf-8").splitlines()
            return cls(set(names))

        raw_json = _download_brotli("packages", channel)
        names = sorted(json.loads(raw_json).get("packages", {}))
        _write_atomic(cache_path, "\n".join(names).encode("utf-8"))
        return cls(set(names))

    def has_package(self, attr_path: str) -> bool:
        """Checks whether a package attribute path exists in packages.json (or via unversioned alias)."""
        return attr_path in self._packages or attr_path in self._normalized_aliases

    def __len__(self) -> int:
        return len(self._packages)
