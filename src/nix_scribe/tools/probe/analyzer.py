from __future__ import annotations

import re

from nix_scribe.tools.probe.archives import normalize_archive_path
from nix_scribe.tools.probe.models import (
    DEFAULT_MAX_PREVIEW_BYTES,
    DEFAULT_MAX_PREVIEW_LINES,
    DEFAULT_MAX_RECIPE_BYTES,
    DEFAULT_MAX_RECIPE_LINES,
    DEFAULT_MAX_SCRIPT_BYTES,
    DEFAULT_MAX_SCRIPT_LINES,
    ArchiveContents,
    ConfigPreview,
    DistroProbeResult,
    SystemdUnit,
)

SYSTEMD_UNIT_PREFIXES: tuple[str, ...] = (
    "/lib/systemd/system/",
    "/usr/lib/systemd/system/",
)
BINARY_DIR_PREFIXES: tuple[str, ...] = (
    "/usr/bin/",
    "/usr/sbin/",
    "/bin/",
    "/sbin/",
)

_ALIAS_RE = re.compile(r"^\s*Alias\s*=\s*(.+)$")
_ETC_PATH_RE = re.compile(r"(?<![A-Za-z0-9._/-])(/etc/[A-Za-z0-9._+/@-]+)")


def extract_systemd_aliases(unit_text: str) -> list[str]:
    """Extracts deduplicated Alias= unit names from a systemd unit file."""
    aliases: list[str] = []
    seen: set[str] = set()
    for line in unit_text.splitlines():
        match = _ALIAS_RE.match(line)
        if not match:
            continue
        for token in match.group(1).split():
            cleaned = token.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                aliases.append(cleaned)
    return aliases


def _is_direct_child(path: str, prefix: str) -> bool:
    if not path.startswith(prefix):
        return False
    remainder = path[len(prefix) :]
    return bool(remainder) and "/" not in remainder


def build_bounded_text_preview(
    raw_bytes: bytes,
    *,
    max_lines: int,
    max_bytes: int,
) -> tuple[str, bool] | None:
    if b"\x00" in raw_bytes[:8192]:
        return None
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None

    truncated = False
    if len(raw_bytes) > max_bytes:
        text = raw_bytes[:max_bytes].decode("utf-8", errors="ignore")
        truncated = True

    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True

    return "\n".join(lines), truncated


def extract_script_etc_hints(
    install_script: str | None,
    ghost_files: list[str],
    known_etc_paths: set[str],
) -> list[str]:
    """Extracts /etc paths referenced in install scripts or RPM %ghost entries."""
    hints: set[str] = set()
    if install_script:
        for match in _ETC_PATH_RE.findall(install_script):
            cleaned = match.rstrip(".,;:)'\"`")
            path = normalize_archive_path(cleaned)
            if path != "/etc" and path not in known_etc_paths:
                hints.add(path)
    for ghost in ghost_files:
        path = normalize_archive_path(ghost)
        if path.startswith("/etc/") and path not in known_etc_paths:
            hints.add(path)
    return sorted(hints)


def analyze_archive(
    contents: ArchiveContents,
    *,
    distro: str,
    package: str,
    version: str | None = None,
    resolution_source: str = "pkgmap",
    include_previews: bool = True,
    include_scripts: bool = False,
    max_preview_lines: int = DEFAULT_MAX_PREVIEW_LINES,
    max_preview_bytes: int = DEFAULT_MAX_PREVIEW_BYTES,
) -> DistroProbeResult:
    """Filters archive contents into scanner-relevant configs, units, binaries, and hints."""
    etc_files_set: set[str] = set()
    etc_dirs_set: set[str] = set()
    binaries_set: set[str] = set()
    systemd_units_map: dict[str, SystemdUnit] = {}

    normalized_files: dict[str, bytes] = {
        normalize_archive_path(k): v for k, v in contents.files.items()
    }

    for raw_dir in contents.dirs:
        path = normalize_archive_path(raw_dir)
        if path.startswith("/etc/"):
            etc_dirs_set.add(path)

    all_non_dir_paths = sorted(
        set(normalized_files.keys())
        | {normalize_archive_path(k) for k in contents.symlinks.keys()}
        | {normalize_archive_path(p) for p in contents.declared_paths}
    )
    for path in all_non_dir_paths:
        if path.startswith("/etc/"):
            etc_files_set.add(path)

        for bin_prefix in BINARY_DIR_PREFIXES:
            if _is_direct_child(path, bin_prefix):
                binaries_set.add(path)
                break

        for unit_prefix in SYSTEMD_UNIT_PREFIXES:
            if _is_direct_child(path, unit_prefix):
                unit_name = path[len(unit_prefix) :]
                aliases: list[str] = []
                if path in normalized_files:
                    unit_text = normalized_files[path].decode("utf-8", errors="replace")
                    aliases = extract_systemd_aliases(unit_text)
                existing = systemd_units_map.get(path)
                if existing is None or (aliases and not existing.aliases):
                    systemd_units_map[path] = SystemdUnit(
                        name=unit_name, path=path, aliases=aliases
                    )
                break

    etc_files = sorted(etc_files_set)
    etc_dirs = sorted(etc_dirs_set)
    binaries = sorted(binaries_set)
    systemd_units = [systemd_units_map[k] for k in sorted(systemd_units_map.keys())]

    config_previews: list[ConfigPreview] = []
    if include_previews:
        for etc_path in etc_files:
            raw_bytes = normalized_files.get(etc_path)
            if raw_bytes is None:
                continue
            preview = build_bounded_text_preview(
                raw_bytes,
                max_lines=max_preview_lines,
                max_bytes=max_preview_bytes,
            )
            if preview is not None:
                text, truncated = preview
                config_previews.append(
                    ConfigPreview(path=etc_path, content=text, truncated=truncated)
                )

    known_etc = etc_files_set | etc_dirs_set
    script_etc_hints = extract_script_etc_hints(
        contents.install_script, contents.ghost_files, known_etc
    )

    install_script_preview: str | None = None
    if contents.install_script and (include_scripts or script_etc_hints):
        bounded = build_bounded_text_preview(
            contents.install_script.encode("utf-8"),
            max_lines=DEFAULT_MAX_SCRIPT_LINES,
            max_bytes=DEFAULT_MAX_SCRIPT_BYTES,
        )
        if bounded is not None:
            script_text, truncated = bounded
            if truncated:
                script_text += "\n... (truncated)"
            install_script_preview = script_text

    recipe_preview: str | None = None
    if contents.recipe_text and (include_previews or include_scripts):
        bounded_recipe = build_bounded_text_preview(
            contents.recipe_text.encode("utf-8"),
            max_lines=DEFAULT_MAX_RECIPE_LINES,
            max_bytes=DEFAULT_MAX_RECIPE_BYTES,
        )
        if bounded_recipe is not None:
            recipe_text, truncated = bounded_recipe
            if truncated:
                recipe_text += "\n... (truncated)"
            recipe_preview = recipe_text

    is_metapackage = (
        contents.source_type == "archive"
        and not etc_files
        and not etc_dirs
        and not systemd_units
        and not binaries
        and bool(contents.depends)
    )

    return DistroProbeResult(
        distro=distro,
        package=package,
        version=version,
        resolution_source=resolution_source,
        source_type=contents.source_type,
        etc_files=etc_files,
        etc_dirs=etc_dirs,
        systemd_units=systemd_units,
        binaries=binaries,
        config_previews=config_previews,
        script_etc_hints=script_etc_hints,
        install_script_preview=install_script_preview,
        recipe_preview=recipe_preview,
        depends=list(contents.depends),
        related_packages=list(contents.related_packages),
        is_metapackage=is_metapackage,
    )
