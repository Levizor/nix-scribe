"""Filesystem-backed configuration reader with drop-in shadowing and deep merging."""

from __future__ import annotations

import fnmatch
import logging
import math
import os
import posixpath
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from deepmerge import always_merger

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext

logger = logging.getLogger(__name__)

_GLOB_CHARS_RE = re.compile(r"[*?\[\]]")


def normalize_config(config: dict[str, Any]) -> dict[str, Any]:
    """Traverses a dictionary and normalizes all string values."""
    normalized = {}
    for k, v in config.items():
        if isinstance(v, dict):
            normalized[k] = normalize_config(v)
        elif isinstance(v, list):
            normalized[k] = [normalize_value(val) for val in v]
        else:
            normalized[k] = normalize_value(v)

    return normalized


def normalize_value(value: Any) -> bool | int | float | str | None:
    """Infers bool, int, or finite float types from a string value."""
    if not isinstance(value, str):
        return value

    lower = value.lower().strip()
    if lower == "true":
        return True
    elif lower == "false":
        return False

    try:
        return int(value)
    except ValueError:
        pass

    try:
        parsed_float = float(value)
        if math.isfinite(parsed_float):
            return parsed_float
    except ValueError:
        pass

    return value


def collect_shadowed_files(
    context: SystemContext,
    directories: list[str],
    *,
    suffix: str | None = None,
) -> list[str]:
    """Resolves systemd-style shadowed drop-in files across directories.

    Directories are evaluated in highest-to-lowest precedence order; the first
    directory containing a given basename claims it (including ``/dev/null``
    masks or broken symlinks). Surviving non-masked regular files are returned
    sorted lexicographically by basename.
    """
    claimed: dict[str, str] = {}
    for directory in directories:
        for entry in context.list_directory(directory):
            if suffix is not None and not entry.endswith(suffix):
                continue
            if entry in claimed:
                continue
            claimed[entry] = posixpath.join(directory, entry)

    return [
        path
        for _, path in sorted(claimed.items(), key=lambda item: item[0])
        if not context.is_masked(path) and context.is_file(path)
    ]


def expand_glob_paths(context: SystemContext, pattern: str) -> list[str]:
    """Expands POSIX glob patterns against ``context`` and returns sorted matching files."""
    normalized = posixpath.normpath(pattern)
    if not _GLOB_CHARS_RE.search(normalized):
        return [normalized] if context.is_file(normalized) else []

    parts = [p for p in normalized.split("/") if p]
    candidates = ["/"]
    for part in parts:
        next_candidates: list[str] = []
        has_glob = bool(_GLOB_CHARS_RE.search(part))
        for base in candidates:
            if has_glob:
                if not context.is_dir(base):
                    continue
                for entry in context.list_directory(base):
                    if fnmatch.fnmatchcase(entry, part):
                        next_candidates.append(posixpath.join(base, entry))
            else:
                child = posixpath.join(base, part)
                if context.path_exists(child):
                    next_candidates.append(child)
        candidates = next_candidates
        if not candidates:
            break

    return [p for p in sorted(candidates) if context.is_file(p)]


class ConfigReader:
    def __init__(
        self,
        system_context: SystemContext,
        parse_function: Callable[[str], dict[str, Any]],
        *,
        normalize: bool = False,
        suffix: str | None = None,
    ):
        self.context = system_context
        self.parse = parse_function
        self.normalize = normalize
        self.suffix = suffix

    def _finalize(self, data: dict[str, Any]) -> dict[str, Any]:
        return normalize_config(data) if self.normalize else data

    def _read_and_parse(self, path: str) -> dict[str, Any] | None:
        content = self.context.read_file(path)
        if content is None:
            return None
        try:
            return self.parse(content)
        except Exception as e:
            logger.warning("Failed to parse %s: %s", path, e)
            return None

    def read_config(self, path: str) -> dict:
        """Reads a config file or merges matching files from a directory.

        When ``path`` is a directory, entries are merged in lexicographical order,
        filtered by ``suffix`` when set, and subdirectories, broken symlinks, or
        unreadable/non-UTF-8/unparseable files are skipped with a warning.
        Unparseable single files are also skipped with a warning and return ``{}``.
        Results are returned raw unless ``normalize=True``.
        """
        try:
            rpath = self.context.resolve_path(path)
        except OSError as e:
            logger.warning("Failed to resolve %s: %s", path, e)
            return {}

        if not os.path.isdir(rpath):
            parsed = self._read_and_parse(path)
            return self._finalize(parsed) if parsed is not None else {}

        merged: dict[str, Any] = {}
        for filename in self.context.list_directory(path):
            if self.suffix is not None and not filename.endswith(self.suffix):
                continue
            file_path = os.path.join(path, filename)
            # list_directory includes dangling symlinks (e.g. systemd /dev/null masks).
            if not self.context.path_exists(file_path):
                continue
            if os.path.isdir(self.context.resolve_path(file_path)):
                continue
            config = self._read_and_parse(file_path)
            if config is not None:
                always_merger.merge(merged, config)

        return self._finalize(merged)

    def read_merge_configs_from_paths_list(self, paths: list[str]) -> dict:
        """Filters existing paths, parses configs, and merges them in order."""
        merged = {}

        for path in paths:
            if not self.context.path_exists(path):
                continue

            config = self.read_config(path)
            always_merger.merge(merged, config)

        return merged

    def read_first(self, paths: list[str]) -> dict[str, Any]:
        """Reads and returns the first surviving non-masked regular file from paths."""
        return self.read_shadowed_configs([], base_files=paths)

    def read_shadowed_configs(
        self,
        dropin_dirs: list[str],
        *,
        base_files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Reads an optional shadowed base file plus systemd-style drop-in directories.

        Both ``base_files`` and ``dropin_dirs`` are ordered highest-to-lowest
        precedence. The winning base file (if any) is parsed first, followed by
        surviving drop-ins in lexicographical basename order.
        """
        paths: list[str] = []
        if base_files:
            for base_path in base_files:
                if not (
                    self.context.is_symlink(base_path)
                    or self.context.path_exists(base_path)
                ):
                    continue
                if not self.context.is_masked(base_path) and self.context.is_file(
                    base_path
                ):
                    paths.append(base_path)
                break

        paths.extend(
            collect_shadowed_files(self.context, dropin_dirs, suffix=self.suffix)
        )
        return self.read_merge_configs_from_paths_list(paths)
