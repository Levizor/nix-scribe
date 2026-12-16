"""Post-scan NixOS default-value filter layer for SystemConfiguration.

Compares emitted leaf options against ``nix_default`` values declared directly
on ``NixModule`` contract options, stripping or annotating redundant defaults
according to the selected ``DefaultsMode``.
"""

from __future__ import annotations

from enum import StrEnum

from nix_scribe.export.expr import NixExpr
from nix_scribe.export.ir import (
    UNSET,
    OptionRecord,
    SystemConfiguration,
    _merge_comments,
    _values_equal,
)

DEFAULT_COMMENT = "matches NixOS default"


class DefaultsMode(StrEnum):
    """Strategy for handling emitted options that match NixOS defaults."""

    KEEP_ENABLE = "keep-enable"
    STRIP = "strip"
    COMMENT = "comment"
    KEEP = "keep"


def filter_defaults(
    config: SystemConfiguration,
    *,
    mode: DefaultsMode = DefaultsMode.KEEP_ENABLE,
) -> tuple[SystemConfiguration, list[OptionRecord]]:
    """Filters or annotates OptionRecords matching declared NixOS defaults.

    Returns (filtered_config, matched_records). Records without a declared
    nix_default or holding NixExpr values are never matched, and records
    carrying an explicit comment or conflict are preserved when stripping so
    scanner hints and warnings are not lost. In KEEP_ENABLE mode, options whose
    final path segment is ``enable`` are also preserved.
    """
    if mode == DefaultsMode.KEEP:
        return config, []

    kept_records: list[OptionRecord] = []
    matched_records: list[OptionRecord] = []

    for record in config.options.values():
        if (
            record.nix_default is UNSET
            or isinstance(record.value, NixExpr)
            or not _values_equal(record.value, record.nix_default)
        ):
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
                nix_default=record.nix_default,
            )
            kept_records.append(annotated)
            matched_records.append(record)

    filtered = config._subset_from_records(kept_records, config.assets)
    return filtered, matched_records
