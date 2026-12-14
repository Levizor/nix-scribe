import logging
import os
import posixpath
from collections.abc import Callable
from typing import Any

from deepmerge import always_merger

from nix_scribe.lib.context import SystemContext

logger = logging.getLogger(__name__)


def normalize_config(config: dict[str, Any]) -> dict[str, Any]:
    """
    Traverses a dictionary and normalizes all string values.
    """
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
    """
    Infers the real type of a string value
    """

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
        return float(value)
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


class ConfigReader:
    def __init__(
        self,
        system_context: SystemContext,
        parse_function: Callable[[str], dict[str, Any]],
        *,
        normalize: bool = True,
        suffix: str | None = None,
    ):
        self.context = system_context
        self.parse = parse_function
        self.normalize = normalize
        self.suffix = suffix

    def _finalize(self, data: dict[str, Any]) -> dict[str, Any]:
        return normalize_config(data) if self.normalize else data

    def _read_and_parse(self, path: str) -> dict[str, Any] | None:
        try:
            content = self.context.read_file(path)
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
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
        Results are passed through ``normalize_config`` unless ``normalize=False``.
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
        """
        Filters existing paths, parses configs and merges in the order of the list of path supplied.
        If one of the paths is a directory, all the files inside directory are treated as configs and also merged.
        """
        merged = {}

        for path in paths:
            if not self.context.path_exists(path):
                continue

            config = self.read_config(path)
            always_merger.merge(merged, config)

        return merged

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
