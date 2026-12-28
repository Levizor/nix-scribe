from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from nix_scribe.export.expr import AnnotatedExpr, collect_expr_assets
from nix_scribe.lib.asset import Asset

OptionPath = tuple[str, ...]


class _UnsetType:
    """Sentinel marking an undeclared optional value (distinct from None)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _UnsetType()

_VALID_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_\-]*$")
_UNESCAPED_QUOTE_SEGMENT_RE = re.compile(r'^"(?:[^"\\]|\\.)*"$')
NIX_KEYWORDS: frozenset[str] = frozenset(
    {"assert", "else", "if", "in", "inherit", "let", "or", "rec", "then", "with"}
)


def _split_dots_outside_quotes(raw_path: str) -> list[str]:
    """Splits a Nix attribute path on dots outside double-quoted segments.

    Examples:
        'networking.hosts."127.0.0.1"' -> ['networking', 'hosts', '"127.0.0.1"']
        'settings."a\\"b".c'           -> ['settings', '"a\\"b"', 'c']
    """
    parts: list[str] = []
    start = 0
    in_quotes = False
    i = 0
    n = len(raw_path)

    while i < n:
        ch = raw_path[i]
        if ch == "\\" and in_quotes:
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "." and not in_quotes:
            parts.append(raw_path[start:i])
            start = i + 1
        i += 1

    parts.append(raw_path[start:])
    return parts


def _unescape_quoted(segment: str) -> str:
    """Strips outer double quotes and unescapes backslash escapes in a Nix key segment.

    Examples:
        '"a\\"b"'        -> 'a"b'
        '"\\${x}\\n"'    -> '${x}\n'
    """
    inner = segment[1:-1]
    out: list[str] = []
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == "\\" and i + 1 < n:
            nxt = inner[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
            elif nxt == "r":
                out.append("\r")
                i += 2
            elif nxt == "t":
                out.append("\t")
                i += 2
            elif nxt == "$":
                out.append("$")
                i += 2
            elif nxt in ('"', "\\"):
                out.append(nxt)
                i += 2
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def normalize_literal_segment(key: str) -> str:
    """Normalizes a single literal attribute key into an unquoted path segment.

    Examples:
        '"wifi.powersave"' -> 'wifi.powersave'
        'wifi.powersave'   -> 'wifi.powersave'
    """
    if _UNESCAPED_QUOTE_SEGMENT_RE.match(key):
        return _unescape_quoted(key)
    return key


def parse_option_path(raw_path: str) -> OptionPath:
    """Parses a Nix option path string into structured path segments.

    Respects double-quoted segments and treats keys containing non-identifier
    unquoted segments (empty parts, special characters, leading digits or hyphens)
    as a single literal segment rather than splitting them.

    Examples:
        'networking.networkmanager.enable' -> ('networking', 'networkmanager', 'enable')
        'networking.hosts."127.0.0.1"'     -> ('networking', 'hosts', '127.0.0.1')
        '127.0.0.1'                        -> ('127.0.0.1',)
        'a..b'                             -> ('a..b',)
    """
    if not raw_path:
        return ()

    if _UNESCAPED_QUOTE_SEGMENT_RE.match(raw_path):
        return (_unescape_quoted(raw_path),)

    if raw_path.startswith(".") or raw_path.endswith("."):
        return (raw_path,)

    parts = _split_dots_outside_quotes(raw_path)
    if len(parts) == 1:
        part = parts[0]
        if _UNESCAPED_QUOTE_SEGMENT_RE.match(part):
            return (_unescape_quoted(part),)
        return (part,)

    for part in parts:
        if not _UNESCAPED_QUOTE_SEGMENT_RE.match(part) and not _VALID_IDENT_RE.match(
            part
        ):
            return (raw_path,)

    segments: list[str] = []
    for part in parts:
        if _UNESCAPED_QUOTE_SEGMENT_RE.match(part):
            segments.append(_unescape_quoted(part))
        else:
            segments.append(part)
    return tuple(segments)


def format_segment(segment: str) -> str:
    """Formats a single option path segment as a valid Nix attribute key.

    Examples:
        'enable'         -> 'enable'
        'wifi.powersave' -> '"wifi.powersave"'
        '${interp}'      -> '"\\${interp}"'
    """
    if _VALID_IDENT_RE.match(segment) and segment not in NIX_KEYWORDS:
        return segment
    escaped = (
        segment.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("${", "\\${")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def format_option_path(path: OptionPath) -> str:
    """Formats structured option path segments into a dotted Nix attribute path.

    Example:
        ('networking', 'hosts', '127.0.0.1') -> 'networking.hosts."127.0.0.1"'
    """
    return ".".join(format_segment(seg) for seg in path)


@dataclass(frozen=True)
class Conflict:
    """Records a conflicting value rejected during configuration merging."""

    source: str
    rejected_value: Any
    secret: bool = False


@dataclass(frozen=True)
class OptionRecord:
    """A resolved leaf NixOS option inside SystemConfiguration with optional provenance."""

    path: OptionPath
    value: Any
    comment: str | None = None
    arguments: frozenset[str] = frozenset()
    source: str | None = None
    conflicts: tuple[Conflict, ...] = ()
    nix_default: Any = UNSET
    secret: bool = False
    redacted: bool = False
    commented: bool = False

    @property
    def key(self) -> str:
        return format_option_path(self.path)


@dataclass(frozen=True)
class AssetRecord:
    """A standalone file asset registered on SystemConfiguration with optional source."""

    asset: Asset
    source: str | None = None


@dataclass(frozen=True)
class SystemMetadata:
    """Host metadata captured during scanning for target architectures."""

    hostname: str | None = None
    system: str = "x86_64-linux"
    os_info: dict[str, str] = field(default_factory=dict)


def _merge_comments(*comments: str | None) -> str | None:
    valid = [c for c in comments if c]
    if not valid:
        return None
    return " | ".join(dict.fromkeys(valid))


def _values_equal(a: Any, b: Any) -> bool:
    """Compares Nix option values strictly distinguishing booleans from integers.

    Example:
        _values_equal(True, 1) -> False
    """
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(
            _values_equal(x, y) for x, y in zip(a, b, strict=True)
        )
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_values_equal(a[k], b[k]) for k in a)
    return bool(a == b)


def _dedupe_list(items: list[Any]) -> list[Any]:
    """Deduplicates a list while preserving order and distinguishing bool from int.

    Example:
        [True, 1, False, 0, True] -> [True, 1, False, 0]
    """
    deduped: list[Any] = []
    seen_hashable: set[tuple[bool, Any]] = set()
    for item in items:
        try:
            key = (isinstance(item, bool), item)
            if key not in seen_hashable:
                seen_hashable.add(key)
                deduped.append(item)
        except TypeError:
            if not any(_values_equal(item, existing) for existing in deduped):
                deduped.append(item)
    return deduped


# Human-oriented output order decoupled from scanner execution phases so LATE
# scanners (e.g. boot.sysctl, networking.firewall) sit with their category.
CATEGORY_ORDER: tuple[str, ...] = (
    "nix",
    "boot",
    "console",
    "time",
    "i18n",
    "hardware",
    "networking",
    "users",
    "security",
    "services",
    "xdg",
    "virtualisation",
    "zramSwap",
    "fonts",
    "programs",
    "environment",
)

_CATEGORY_RANK: dict[str, int] = {name: idx for idx, name in enumerate(CATEGORY_ORDER)}


def _category_sort_key(category: str) -> tuple[int, str]:
    rank = _CATEGORY_RANK.get(category)
    if rank is not None:
        return (rank, "")
    return (len(CATEGORY_ORDER), category)


def _infer_category(path: OptionPath, source: str | None) -> str:
    if source:
        return source.split(".")[0]
    return path[0] if path else "default"


def _infer_component(path: OptionPath, source: str | None) -> str:
    if source:
        return source
    if len(path) >= 2:
        return ".".join(path[:2])
    return path[0] if path else "default"


class SystemConfiguration:
    """Deterministic, collision-resolved NixOS configuration IR with optional provenance."""

    def __init__(
        self,
        metadata: SystemMetadata | None = None,
    ) -> None:
        self.options: dict[OptionPath, OptionRecord] = {}
        self.sources: dict[str, str] = {}
        self.assets: list[AssetRecord] = []
        self.metadata: SystemMetadata = metadata or SystemMetadata()

    def _to_path(self, path: OptionPath | str) -> OptionPath:
        return parse_option_path(path) if isinstance(path, str) else path

    def add_record(self, record: OptionRecord) -> Conflict | None:
        """Inserts or merges an OptionRecord, returning a Conflict if values disagree."""
        if not record.path:
            raise ValueError("Option path must not be empty.")

        if record.path not in self.options:
            self.options[record.path] = record
            return None

        existing = self.options[record.path]
        merged_comment = _merge_comments(existing.comment, record.comment)
        merged_args = existing.arguments | record.arguments
        merged_default = (
            existing.nix_default
            if existing.nix_default is not UNSET
            else record.nix_default
        )
        merged_conflicts = (*existing.conflicts, *record.conflicts)
        merged_secret = existing.secret or record.secret
        merged_redacted = existing.redacted or record.redacted

        # An active option always takes precedence over a commented-out suggestion.
        if existing.commented and not record.commented:
            self.options[record.path] = replace(
                record,
                comment=_merge_comments(existing.comment, record.comment),
                arguments=merged_args,
                conflicts=merged_conflicts,
                nix_default=merged_default,
                secret=merged_secret,
                redacted=merged_redacted,
                commented=False,
            )
            return None
        if not existing.commented and record.commented:
            self.options[record.path] = replace(
                existing,
                comment=_merge_comments(existing.comment, record.comment),
                arguments=merged_args,
                conflicts=merged_conflicts,
                nix_default=merged_default,
                secret=merged_secret,
                redacted=merged_redacted,
            )
            return None

        if isinstance(existing.value, list) and isinstance(record.value, list):
            self.options[record.path] = replace(
                existing,
                value=_dedupe_list([*existing.value, *record.value]),
                comment=merged_comment,
                arguments=merged_args,
                conflicts=merged_conflicts,
                nix_default=merged_default,
                secret=merged_secret,
                redacted=merged_redacted,
            )
            return None

        if _values_equal(existing.value, record.value):
            self.options[record.path] = replace(
                existing,
                comment=merged_comment,
                arguments=merged_args,
                conflicts=merged_conflicts,
                nix_default=merged_default,
                secret=merged_secret,
                redacted=merged_redacted,
            )
            return None

        conflict = Conflict(
            source=record.source or "<unknown>",
            rejected_value=record.value,
            secret=merged_secret,
        )
        self.options[record.path] = replace(
            existing,
            conflicts=(*existing.conflicts, conflict, *record.conflicts),
            nix_default=merged_default,
            secret=merged_secret,
            redacted=merged_redacted,
        )
        return conflict

    def set_option(
        self,
        path: OptionPath | str,
        value: Any,
        *,
        comment: str | None = None,
        arguments: Iterable[str] = (),
        source: str | None = None,
        nix_default: Any = UNSET,
        secret: bool = False,
        redacted: bool = False,
        commented: bool = False,
    ) -> Conflict | None:
        """Inserts or merges a leaf option, returning a Conflict if values disagree."""
        norm_path = self._to_path(path)
        return self.add_record(
            OptionRecord(
                path=norm_path,
                value=value,
                comment=comment,
                arguments=frozenset(arguments),
                source=source,
                nix_default=nix_default,
                secret=secret,
                redacted=redacted,
                commented=commented,
            )
        )

    def add_asset(self, asset: Asset, source: str | None = None) -> None:
        record = AssetRecord(asset=asset, source=source)
        if record not in self.assets:
            self.assets.append(record)

    def merge(self, other: SystemConfiguration) -> list[Conflict]:
        """Merges another SystemConfiguration into self, returning any option conflicts."""
        for src, desc in other.sources.items():
            if src not in self.sources or desc:
                self.sources[src] = desc

        conflicts: list[Conflict] = []
        for record in other.options.values():
            conflict = self.add_record(record)
            if conflict is not None:
                conflicts.append(conflict)

        for asset_record in other.assets:
            self.add_asset(asset_record.asset, source=asset_record.source)

        return conflicts

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        source: str | None = None,
        metadata: SystemMetadata | None = None,
    ) -> SystemConfiguration:
        """Builds a SystemConfiguration from a plain nested dictionary (e.g. existing config)."""
        config = cls(metadata=metadata)

        def walk(node: dict[str, Any], prefix: OptionPath) -> None:
            for k, v in node.items():
                seg = normalize_literal_segment(str(k))
                path = (*prefix, seg)
                comment: str | None = None
                while isinstance(v, AnnotatedExpr) and not v.inline:
                    comment = _merge_comments(comment, v.comment)
                    v = v.value
                if isinstance(v, dict) and v:
                    before_len = len(config.options) if comment else 0
                    walk(v, path)
                    if comment and len(config.options) > before_len:
                        first_path = next(
                            p for i, p in enumerate(config.options) if i == before_len
                        )
                        first = config.options[first_path]
                        config.options[first_path] = replace(
                            first,
                            comment=_merge_comments(comment, first.comment),
                        )
                else:
                    config.set_option(path, v, comment=comment, source=source)
                    for asset in collect_expr_assets(v):
                        config.add_asset(asset, source=source)

        walk(data, ())
        return config

    def get(self, path: OptionPath | str) -> OptionRecord | None:
        return self.options.get(self._to_path(path))

    def subtree(self, prefix: OptionPath | str) -> SystemConfiguration:
        """Returns a new SystemConfiguration sliced to options starting with prefix."""
        norm_prefix = self._to_path(prefix)
        plen = len(norm_prefix)
        sub = SystemConfiguration(metadata=self.metadata)
        included_sources: set[str] = set()

        for path, record in self.options.items():
            if path[:plen] == norm_prefix:
                sub.options[path] = record
                if record.source is not None:
                    included_sources.add(record.source)

        for asset_record in self.assets:
            if (
                asset_record.source is not None
                and parse_option_path(asset_record.source)[:plen] == norm_prefix
            ):
                sub.add_asset(asset_record.asset, source=asset_record.source)
                included_sources.add(asset_record.source)

        for src in included_sources:
            if src in self.sources:
                sub.sources[src] = self.sources[src]

        return sub

    def _subset_from_records(
        self,
        records: list[OptionRecord],
        assets: list[AssetRecord],
    ) -> SystemConfiguration:
        sub = SystemConfiguration(metadata=self.metadata)
        active_sources: set[str] = set()
        for record in records:
            sub.options[record.path] = record
            if record.source is not None:
                active_sources.add(record.source)
        for asset_record in assets:
            sub.add_asset(asset_record.asset, source=asset_record.source)
            if asset_record.source is not None:
                active_sources.add(asset_record.source)
        for src in active_sources:
            if src in self.sources:
                sub.sources[src] = self.sources[src]
        return sub

    def by_source(self) -> list[tuple[str | None, list[OptionRecord]]]:
        """Groups options by provenance source, sorted by CATEGORY_ORDER."""
        grouped: dict[str | None, list[OptionRecord]] = {}
        for record in self.options.values():
            grouped.setdefault(record.source, []).append(record)
        return sorted(
            grouped.items(),
            key=lambda item: _category_sort_key(
                _infer_category(item[1][0].path if item[1] else (), item[0])
            ),
        )

    def by_category(self) -> dict[str, SystemConfiguration]:
        """Partitions configuration by top-level category, sorted by CATEGORY_ORDER."""
        opt_buckets: dict[str, list[OptionRecord]] = {}
        asset_buckets: dict[str, list[AssetRecord]] = {}

        for record in self.options.values():
            cat = _infer_category(record.path, record.source)
            opt_buckets.setdefault(cat, []).append(record)

        for asset_record in self.assets:
            cat = _infer_category((), asset_record.source)
            asset_buckets.setdefault(cat, []).append(asset_record)
            opt_buckets.setdefault(cat, [])

        return {
            cat: self._subset_from_records(opt_buckets[cat], asset_buckets.get(cat, []))
            for cat in sorted(opt_buckets, key=_category_sort_key)
        }

    def by_component(self) -> dict[str, SystemConfiguration]:
        """Partitions configuration by component (from source or two-segment option path)."""
        opt_buckets: dict[str, list[OptionRecord]] = {}
        asset_buckets: dict[str, list[AssetRecord]] = {}

        for record in self.options.values():
            comp = _infer_component(record.path, record.source)
            opt_buckets.setdefault(comp, []).append(record)

        for asset_record in self.assets:
            comp = _infer_component((), asset_record.source)
            asset_buckets.setdefault(comp, []).append(asset_record)
            opt_buckets.setdefault(comp, [])

        return {
            comp: self._subset_from_records(
                opt_buckets[comp], asset_buckets.get(comp, [])
            )
            for comp in opt_buckets
        }

    def all_arguments(self) -> frozenset[str]:
        """Returns all Nix module function arguments required across options."""
        args: set[str] = set()
        for record in self.options.values():
            args.update(record.arguments)
        return frozenset(args)

    def all_assets(self) -> list[Asset]:
        """Returns all standalone and option-referenced Assets without duplicates."""
        seen: list[Asset] = []
        for record in self.options.values():
            for asset in collect_expr_assets(record.value):
                if asset not in seen:
                    seen.append(asset)
        for asset_record in self.assets:
            if asset_record.asset not in seen:
                seen.append(asset_record.asset)
        return seen

    def __contains__(self, path: object) -> bool:
        if isinstance(path, tuple):
            return path in self.options
        if isinstance(path, str):
            return parse_option_path(path) in self.options
        return False

    def __len__(self) -> int:
        return len(self.options)

    def __bool__(self) -> bool:
        return bool(self.options or self.assets)

    def __iter__(self) -> Iterator[OptionRecord]:
        return iter(self.options.values())
