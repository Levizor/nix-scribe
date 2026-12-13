from __future__ import annotations

from typing import Any

from nix_scribe.export.expr import AnnotatedExpr, CommentedExpr
from nix_scribe.export.ir import (
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    normalize_literal_segment,
    parse_option_path,
)
from nix_scribe.lib.nix_module import (
    NixModule,
    get_option_metadata,
)


def _combine_comments(*parts: str | None) -> str | None:
    valid = [p for p in parts if p]
    if not valid:
        return None
    return " | ".join(dict.fromkeys(valid))


def _serialize_value(
    val: Any,
    root_opts: dict[str, Any] | None = None,
    collected_args: set[str] | None = None,
) -> Any:
    """Serializes a module option value recursively into plain dicts/lists for emit_dict."""
    if isinstance(val, CommentedExpr):
        return None

    if isinstance(val, AnnotatedExpr) and not val.inline:
        inner = _serialize_value(
            val.value,
            root_opts=root_opts,
            collected_args=collected_args,
        )
        if inner is None or (isinstance(inner, dict) and not inner):
            return None
        return inner

    if isinstance(val, NixModule):
        scoped, child_root, child_args = _serialize_fields(val)
        if root_opts is not None:
            root_opts.update(child_root)
        if collected_args is not None:
            collected_args.update(child_args)
        return scoped if scoped else None

    if isinstance(val, dict):
        return {
            k: s
            for k, v in val.items()
            if (
                s := _serialize_value(
                    v,
                    root_opts=root_opts,
                    collected_args=collected_args,
                )
            )
            is not None
        }

    if isinstance(val, (list, tuple, set)):
        return [
            s
            for item in val
            if (
                s := _serialize_value(
                    item,
                    root_opts=root_opts,
                    collected_args=collected_args,
                )
            )
            is not None
        ]

    return val


def _serialize_fields(
    module: NixModule,
) -> tuple[dict[str, Any], dict[str, Any], set[str]]:
    """Serializes active module fields into scoped options, root options, and arguments."""
    scoped: dict[str, Any] = {}
    root_opts: dict[str, Any] = {}
    active_args: set[str] = set(module._declared_arguments) | set(
        getattr(module, "_extra_arguments", ())
    )

    for f, val in module.configured_fields():
        serialized_val = _serialize_value(
            val,
            root_opts=root_opts,
            collected_args=active_args,
        )
        if serialized_val is None or (
            isinstance(serialized_val, (dict, list)) and not serialized_val
        ):
            continue

        meta = get_option_metadata(f)
        if meta.arguments:
            active_args.update(meta.arguments)

        nix_path: str = meta.path if meta.path is not None else f.name
        is_inline: bool = meta.inline or nix_path == ""

        target = root_opts if meta.root else scoped
        if is_inline:
            if isinstance(serialized_val, dict):
                target.update(serialized_val)
        else:
            target[nix_path] = serialized_val

    return scoped, root_opts, active_args


def emit_dict(module: NixModule) -> dict[str, Any]:
    """Serializes active module options into a plain dictionary."""
    scoped, root_opts, _ = _serialize_fields(module)
    if root_opts:
        return {**scoped, **root_opts}
    return scoped


def _emit_value_records(
    val: Any,
    path: OptionPath,
    comment: str | None,
    field_args: frozenset[str],
    source: str | None,
    records: list[OptionRecord],
    root_records: list[OptionRecord],
    *,
    commented: bool = False,
) -> None:
    """Recursively collects leaf OptionRecord instances from a configured option value."""
    if isinstance(val, CommentedExpr):
        _emit_value_records(
            val.value,
            path,
            _combine_comments(comment, val.comment),
            field_args,
            source,
            records,
            root_records,
            commented=True,
        )
        return

    if isinstance(val, AnnotatedExpr) and not val.inline:
        _emit_value_records(
            val.value,
            path,
            _combine_comments(comment, val.comment),
            field_args,
            source,
            records,
            root_records,
            commented=commented,
        )
        return

    if isinstance(val, NixModule):
        if commented:
            serialized = _serialize_value(val)
            if serialized:
                records.append(
                    OptionRecord(
                        path=path,
                        value=serialized,
                        comment=comment,
                        arguments=frozenset(),
                        source=source,
                        commented=True,
                    )
                )
            return
        before = len(records)
        _collect_module_records(
            val,
            path,
            source=source,
            records=records,
            root_records=root_records,
            inherited_args=field_args,
        )
        if comment and len(records) > before:
            first = records[before]
            records[before] = OptionRecord(
                path=first.path,
                value=first.value,
                comment=_combine_comments(comment, first.comment),
                arguments=first.arguments,
                source=first.source,
                commented=first.commented,
            )
        return

    if isinstance(val, dict):
        if not val:
            return
        if commented:
            serialized = _serialize_value(val)
            if serialized:
                records.append(
                    OptionRecord(
                        path=path,
                        value=serialized,
                        comment=comment,
                        arguments=frozenset(),
                        source=source,
                        commented=True,
                    )
                )
            return
        before = len(records)
        for k, v in val.items():
            seg = normalize_literal_segment(str(k))
            _emit_value_records(
                v,
                (*path, seg),
                None,
                field_args,
                source,
                records,
                root_records,
            )
        if comment and len(records) > before:
            first = records[before]
            records[before] = OptionRecord(
                path=first.path,
                value=first.value,
                comment=_combine_comments(comment, first.comment),
                arguments=first.arguments,
                source=first.source,
                commented=first.commented,
            )
        return

    if isinstance(val, (list, tuple, set)):
        list_args: set[str] = set()
        serialized_list = _serialize_value(
            val,
            collected_args=list_args,
        )
        if not serialized_list:
            return
        records.append(
            OptionRecord(
                path=path,
                value=serialized_list,
                comment=comment,
                arguments=frozenset()
                if commented
                else (field_args | frozenset(list_args)),
                source=source,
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
            arguments=frozenset() if commented else field_args,
            source=source,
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
) -> None:
    """Collects OptionRecord leaves from a NixModule instance."""
    module_args = (
        inherited_args
        | frozenset(module._declared_arguments)
        | frozenset(getattr(module, "_extra_arguments", ()))
    )

    for f, val in module.configured_fields():
        raw_val = getattr(module, f.name)
        dyn_comment = (
            raw_val.comment
            if isinstance(raw_val, AnnotatedExpr) and not raw_val.inline
            else None
        )

        meta = get_option_metadata(f)
        merged_comment = _combine_comments(meta.comment, dyn_comment)
        field_args = module_args | frozenset(meta.arguments)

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
        cfg.set_option(
            rec.path,
            rec.value,
            comment=rec.comment,
            arguments=rec.arguments,
            source=rec.source,
            commented=rec.commented,
        )

    for asset in assets:
        cfg.add_asset(asset, source=effective_source)

    return cfg
