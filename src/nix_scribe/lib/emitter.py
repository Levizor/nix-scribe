from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from nix_scribe.export.expr import unwrap_annotated
from nix_scribe.export.ir import (
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    normalize_literal_segment,
    parse_option_path,
)
from nix_scribe.lib.nix_module import (
    UNSET,
    NixModule,
    get_option_metadata,
)


def _combine_comments(*parts: str | None) -> str | None:
    valid = [p for p in parts if p]
    if not valid:
        return None
    return " | ".join(dict.fromkeys(valid))


def _serialize_list_item(
    val: Any,
    collected_args: set[str],
) -> Any:
    """Converts a value inside a list into plain Nix-renderable structures."""
    inner, _, _, _ = unwrap_annotated(val)
    if isinstance(inner, NixModule):
        records: list[OptionRecord] = []
        root_records: list[OptionRecord] = []
        _collect_module_records(
            inner, (), source=None, records=records, root_records=root_records
        )
        nested: dict[str, Any] = {}
        for rec in (*records, *root_records):
            collected_args.update(rec.arguments)
            target = nested
            for seg in rec.path[:-1]:
                target = target.setdefault(seg, {})
            if rec.path:
                target[rec.path[-1]] = rec.value
        return nested or None

    if isinstance(inner, Mapping):
        result: dict[str, Any] = {}
        for k, v in inner.items():
            s = _serialize_list_item(v, collected_args)
            if s is not None:
                result[k] = s
        return result

    if isinstance(inner, (list, tuple, set, frozenset)):
        return [
            s
            for item in inner
            if (s := _serialize_list_item(item, collected_args)) is not None
        ]

    return inner


def _emit_value_records(
    val: Any,
    path: OptionPath,
    comment: str | None,
    field_args: frozenset[str],
    source: str | None,
    records: list[OptionRecord],
    root_records: list[OptionRecord],
    nix_default: Any = UNSET,
    secret: bool = False,
    commented: bool = False,
) -> None:
    """Recursively collects leaf OptionRecord instances from a configured option value."""
    inner, block_comments, _, inner_commented = unwrap_annotated(val)
    if inner is not val:
        _emit_value_records(
            inner,
            path,
            _combine_comments(comment, *block_comments),
            field_args,
            source,
            records,
            root_records,
            nix_default=nix_default,
            secret=secret,
            commented=commented or inner_commented,
        )
        return

    if isinstance(val, NixModule):
        before = len(records)
        _collect_module_records(
            val,
            path,
            source=source,
            records=records,
            root_records=root_records,
            inherited_args=field_args,
            inherited_secret=secret,
            inherited_commented=commented,
        )
        if comment and len(records) > before:
            first = records[before]
            records[before] = replace(
                first,
                comment=_combine_comments(comment, first.comment),
            )
        return

    if isinstance(val, Mapping):
        if not val:
            return
        before = len(records)
        for k, v in val.items():
            seg = normalize_literal_segment(str(k))
            child_default = (
                nix_default.get(seg, nix_default.get(str(k), UNSET))
                if isinstance(nix_default, dict)
                else UNSET
            )
            _emit_value_records(
                v,
                (*path, seg),
                None,
                field_args,
                source,
                records,
                root_records,
                nix_default=child_default,
                secret=secret,
                commented=commented,
            )
        if comment and len(records) > before:
            first = records[before]
            records[before] = replace(
                first,
                comment=_combine_comments(comment, first.comment),
            )
        return

    if isinstance(val, (list, tuple, set, frozenset)):
        list_args: set[str] = set()
        serialized_list = _serialize_list_item(val, list_args)
        if not serialized_list:
            return
        records.append(
            OptionRecord(
                path=path,
                value=serialized_list,
                comment=comment,
                arguments=field_args | frozenset(list_args),
                source=source,
                nix_default=nix_default,
                secret=secret,
                commented=commented,
            )
        )
        return

    if val is None:
        return

    records.append(
        OptionRecord(
            path=path,
            value=val,
            comment=comment,
            arguments=field_args,
            source=source,
            nix_default=nix_default,
            secret=secret,
            commented=commented,
        )
    )


def _collect_module_records(
    module: NixModule,
    base_path: OptionPath,
    source: str | None,
    records: list[OptionRecord],
    root_records: list[OptionRecord],
    inherited_args: frozenset[str] = frozenset(),
    inherited_secret: bool = False,
    inherited_commented: bool = False,
) -> None:
    """Collects OptionRecord leaves from a NixModule instance."""
    module_args = (
        inherited_args
        | frozenset(module._declared_arguments)
        | frozenset(getattr(module, "_extra_arguments", ()))
    )

    for f, val in module.configured_fields():
        raw_val = getattr(module, f.name)
        _, block_comments, _, dyn_commented = unwrap_annotated(raw_val)

        meta = get_option_metadata(f)
        merged_comment = _combine_comments(meta.comment, *block_comments)
        field_args = module_args | frozenset(meta.arguments)
        field_secret = inherited_secret or meta.secret
        field_commented = inherited_commented or dyn_commented

        nix_path: str = meta.path if meta.path is not None else f.name
        is_inline: bool = meta.inline or nix_path == ""

        if meta.root:
            field_path = () if is_inline else parse_option_path(nix_path)
            target = root_records
        else:
            field_path = (
                base_path if is_inline else (*base_path, *parse_option_path(nix_path))
            )
            target = records

        _emit_value_records(
            val,
            field_path,
            merged_comment,
            field_args,
            source,
            target,
            root_records,
            nix_default=meta.nix_default,
            secret=field_secret,
            commented=field_commented,
        )


def emit_config(
    module: NixModule,
    source: str = "",
    description: str = "",
    prefix: str | None = None,
) -> SystemConfiguration:
    """Compiles a NixModule directly into a single-module SystemConfiguration.

    Example:
        NetworkManager(enable=True, wifi=NetworkManagerWifi(powersave=False))
        -> SystemConfiguration with ('networking', 'networkmanager', 'enable'): True
           and ('networking', 'networkmanager', 'wifi', 'powersave'): False
    """
    effective_prefix = module.prefix if module.prefix is not None else (prefix or "")
    base_path = parse_option_path(effective_prefix) if effective_prefix else ()
    effective_source = source or effective_prefix or module.__class__.__name__

    records: list[OptionRecord] = []
    root_records: list[OptionRecord] = []

    _collect_module_records(
        module,
        base_path,
        source=effective_source,
        records=records,
        root_records=root_records,
    )

    assets = sorted(module.resolve_assets(), key=lambda a: a.target_filename)
    cfg = SystemConfiguration()
    if not records and not root_records and not assets:
        return cfg

    doc_description = (
        (module.__doc__ or "").strip().split("\n")[0] if module.__doc__ else ""
    )
    cfg.sources[effective_source] = description or doc_description

    for rec in (*records, *root_records):
        cfg.add_record(rec)

    for asset in assets:
        cfg.add_asset(asset, source=effective_source)

    return cfg
