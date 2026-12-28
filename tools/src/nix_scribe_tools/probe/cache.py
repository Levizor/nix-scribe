from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

from nix_scribe_tools.cache import (
    DEFAULT_CACHE_TTL_SECONDS,
    get_base_cache_dir,
    is_cache_fresh,
    write_atomic,
)
from nix_scribe_tools.probe.analyzer import build_bounded_text_preview
from nix_scribe_tools.probe.models import (
    ConfigPreview,
    DistroProbeResult,
    SystemdUnit,
)

_SAFE_CACHE_NAME_RE = re.compile(r"[^A-Za-z0-9._+-]+")


def get_probe_cache_dir() -> Path:
    """Returns the local cache directory for probe reports and repo indices."""
    return get_base_cache_dir() / "probes"


def probe_cache_path(
    cache_dir: Path, distro: str, package: str, *, scope: str | None = None
) -> Path:
    safe_pkg = _SAFE_CACHE_NAME_RE.sub("_", package)
    if scope:
        safe_scope = _SAFE_CACHE_NAME_RE.sub("_", scope)
        return cache_dir / distro / safe_scope / f"{safe_pkg}.json"
    return cache_dir / distro / f"{safe_pkg}.json"


def _bound_cached_preview(
    preview: ConfigPreview,
    *,
    max_preview_lines: int,
    max_preview_bytes: int,
) -> ConfigPreview:
    bounded = build_bounded_text_preview(
        preview.content.encode("utf-8"),
        max_lines=max_preview_lines,
        max_bytes=max_preview_bytes,
    )
    if bounded is None:
        return preview
    text, re_truncated = bounded
    return ConfigPreview(
        path=preview.path,
        content=text,
        truncated=preview.truncated or re_truncated,
    )


def save_cached_distro_result(
    cache_path: Path,
    result: DistroProbeResult,
    *,
    include_previews: bool,
    include_scripts: bool,
    max_preview_lines: int,
    max_preview_bytes: int,
) -> None:
    payload = {
        "options": {
            "include_previews": include_previews,
            "include_scripts": include_scripts,
            "max_preview_lines": max_preview_lines,
            "max_preview_bytes": max_preview_bytes,
        },
        "result": dataclasses.asdict(result),
    }
    write_atomic(cache_path, json.dumps(payload, indent=2).encode("utf-8"))


def load_cached_distro_result(
    cache_path: Path,
    *,
    resolution_source: str,
    include_previews: bool,
    include_scripts: bool,
    max_preview_lines: int,
    max_preview_bytes: int,
    force_refresh: bool,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> DistroProbeResult | None:
    if not is_cache_fresh(cache_path, ttl_seconds, force_refresh):
        return None
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        opts = raw.get("options", {})
        if include_previews and not opts.get("include_previews", False):
            return None
        if include_scripts and not opts.get("include_scripts", False):
            return None
        if include_previews and (
            opts.get("max_preview_lines", 0) < max_preview_lines
            or opts.get("max_preview_bytes", 0) < max_preview_bytes
        ):
            return None

        res_data = raw["result"]
        units = [SystemdUnit(**u) for u in res_data.get("systemd_units", [])]
        previews = (
            [
                _bound_cached_preview(
                    ConfigPreview(**p),
                    max_preview_lines=max_preview_lines,
                    max_preview_bytes=max_preview_bytes,
                )
                for p in res_data.get("config_previews", [])
            ]
            if include_previews
            else []
        )
        script_preview = res_data.get("install_script_preview")
        if not include_scripts and not res_data.get("script_etc_hints"):
            script_preview = None
        recipe_preview = (
            res_data.get("recipe_preview")
            if (include_previews or include_scripts)
            else None
        )
        return DistroProbeResult(
            distro=res_data["distro"],
            package=res_data.get("package"),
            version=res_data.get("version"),
            resolution_source=resolution_source,
            source_type=res_data.get("source_type", "archive"),
            etc_files=res_data.get("etc_files", []),
            etc_dirs=res_data.get("etc_dirs", []),
            systemd_units=units,
            binaries=res_data.get("binaries", []),
            config_previews=previews,
            script_etc_hints=res_data.get("script_etc_hints", []),
            install_script_preview=script_preview,
            recipe_preview=recipe_preview,
            depends=res_data.get("depends", []),
            related_packages=res_data.get("related_packages", []),
            is_metapackage=res_data.get("is_metapackage", False),
            from_cache=True,
            error=None,
        )
    except (KeyError, TypeError, ValueError, OSError):
        return None
