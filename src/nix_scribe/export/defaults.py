"""Post-scan NixOS default-value filter layer for SystemConfiguration.

Compares emitted leaf options against bundled NixOS defaults generated offline
from pinned nixpkgs, stripping or annotating redundant defaults according to
the selected DefaultsMode.
"""

from __future__ import annotations

import functools
import importlib.resources
import json
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any

from nix_scribe.export.expr import NixExpr
from nix_scribe.export.ir import (
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    _merge_comments,
    _values_equal,
)

DEFAULT_COMMENT = "matches NixOS default"
WILDCARD_SEGMENT = "<name>"


class DefaultsMode(StrEnum):
    """Strategy for handling emitted options that match NixOS defaults."""

    KEEP_ENABLE = "keep-enable"
    STRIP = "strip"
    COMMENT = "comment"
    KEEP = "keep"


@functools.lru_cache(maxsize=1)
def _load_bundled_defaults() -> dict[str, Any]:
    resource = importlib.resources.files("nix_scribe.data").joinpath(
        "nixos_defaults.json"
    )
    data = json.loads(resource.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Bundled nixos_defaults.json must contain a JSON object")
    return data


def load_nixos_defaults(path: Path | None = None) -> dict[str, Any]:
    """Loads NixOS default option values from bundled package data or a custom JSON path."""
    if path is None:
        return dict(_load_bundled_defaults())
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Defaults file {path} must contain a JSON object")
    return data


def match_default(
    path: OptionPath,
    defaults: Mapping[str, Any],
) -> tuple[bool, Any]:
    """Looks up a NixOS default value for path via exact match then <name> wildcards."""
    if not path:
        return False, None

    exact_key = ".".join(path)
    if exact_key in defaults:
        return True, defaults[exact_key]

    for idx in range(len(path)):
        candidate = ".".join((*path[:idx], WILDCARD_SEGMENT, *path[idx + 1 :]))
        if candidate in defaults:
            return True, defaults[candidate]

    for key, val in defaults.items():
        if WILDCARD_SEGMENT not in key:
            continue
        parts = key.split(".")
        if len(parts) != len(path):
            continue
        if all(
            part == WILDCARD_SEGMENT or part == seg
            for part, seg in zip(parts, path, strict=True)
        ):
            return True, val

    return False, None


def filter_defaults(
    config: SystemConfiguration,
    *,
    mode: DefaultsMode = DefaultsMode.KEEP_ENABLE,
    defaults: Mapping[str, Any] | None = None,
) -> tuple[SystemConfiguration, list[OptionRecord]]:
    """Filters or annotates OptionRecords matching NixOS defaults.

    Returns (filtered_config, matched_records). Records holding NixExpr values
    are never matched, and records carrying an explicit comment or conflict are
    preserved when stripping so scanner hints and warnings are not lost. In
    KEEP_ENABLE mode, options whose final path segment is ``enable`` are also
    preserved.
    """
    if mode == DefaultsMode.KEEP:
        return config, []

    active_defaults = load_nixos_defaults() if defaults is None else defaults
    kept_records: list[OptionRecord] = []
    matched_records: list[OptionRecord] = []

    for record in config.options.values():
        if isinstance(record.value, NixExpr):
            kept_records.append(record)
            continue

        found, default_val = match_default(record.path, active_defaults)
        if not found or not _values_equal(record.value, default_val):
            kept_records.append(record)
            continue

        if mode in (DefaultsMode.KEEP_ENABLE, DefaultsMode.STRIP):
            if (
                record.comment
                or record.conflicts
                or (mode == DefaultsMode.KEEP_ENABLE and record.path[-1] == "enable")
            ):
                kept_records.append(record)
            else:
                matched_records.append(record)
        elif mode == DefaultsMode.COMMENT:
            annotated = OptionRecord(
                path=record.path,
                value=record.value,
                comment=_merge_comments(record.comment, DEFAULT_COMMENT),
                arguments=record.arguments,
                source=record.source,
                conflicts=record.conflicts,
            )
            kept_records.append(annotated)
            matched_records.append(record)

    filtered = config._subset_from_records(kept_records, config.assets)
    return filtered, matched_records
