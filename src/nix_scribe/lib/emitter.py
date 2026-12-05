from __future__ import annotations

from typing import Any

from nix_scribe.export.expr import AnnotatedExpr
from nix_scribe.export.ir import (
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    normalize_literal_segment,
    parse_option_path,
)
from nix_scribe.lib.nix_fragment import NixFragment, NixValue, combined_comments
from nix_scribe.lib.nix_module import (
    NixModule,
    get_option_metadata,
)


def _serialize_value(
    val: Any,
    preserve_comments: bool,
    root_opts: dict[str, Any] | None = None,
    collected_args: set[str] | None = None,
) -> Any:
    """Serializes a module option value recursively, handling NixValue/AnnotatedExpr wrappers and collections."""
    if isinstance(val, NixValue) or (isinstance(val, AnnotatedExpr) and not val.inline):
        inner = _serialize_value(
            val.value,
            preserve_comments,
            root_opts=root_opts,
            collected_args=collected_args,
        )
        if inner is None or (isinstance(inner, dict) and not inner):
            return None
        if preserve_comments and val.comment:
            return NixValue(value=inner, comment=val.comment)
        return inner

    if isinstance(val, NixModule):
        scoped, child_root, child_args = _serialize_fields(
            val,
            preserve_comments=preserve_comments,
        )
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
                    preserve_comments,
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
                    preserve_comments,
                    root_opts=root_opts,
                    collected_args=collected_args,
                )
            )
            is not None
        ]

    return val


def _serialize_fields(
    module: NixModule,
    preserve_comments: bool = True,
) -> tuple[dict[str, Any], dict[str, Any], set[str]]:
    """Serializes fields of a module into scoped options, root options, and active arguments."""
    scoped: dict[str, Any] = {}
    root_opts: dict[str, Any] = {}
    active_args: set[str] = set(module._declared_arguments) | set(
        getattr(module, "_extra_arguments", ())
    )

    for f, val in module.configured_fields():
        raw_val = getattr(module, f.name)
        if isinstance(raw_val, NixValue):
            dyn_comment = raw_val.comment
        elif isinstance(raw_val, AnnotatedExpr) and not raw_val.inline:
            dyn_comment = raw_val.comment
        else:
            dyn_comment = None

        serialized_val = _serialize_value(
            val,
            preserve_comments=preserve_comments,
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

        merged_comment = combined_comments(meta.comment, dyn_comment)
        if preserve_comments and merged_comment:
            serialized_val = NixValue(value=serialized_val, comment=merged_comment)

        nix_path: str = meta.path if meta.path is not None else f.name
        is_inline: bool = meta.inline or nix_path == ""

        target = root_opts if meta.root else scoped
        if is_inline:
            raw_dict = (
                serialized_val.value
                if isinstance(serialized_val, NixValue)
                else serialized_val
            )
            if isinstance(raw_dict, dict):
                target.update(raw_dict)
        else:
            target[nix_path] = serialized_val

    return scoped, root_opts, active_args


def emit_dict(module: NixModule) -> dict[str, Any]:
    """Serializes active module options into a plain dictionary without NixValue wrappers."""
    scoped, root_opts, _ = _serialize_fields(module, preserve_comments=False)
    if root_opts:
        return {**scoped, **root_opts}
    return scoped


def emit_nix_fragment(
    module: NixModule,
    name: str = "",
    description: str = "",
    prefix: str | None = None,
) -> NixFragment:
    """Compiles a NixModule into a NixFragment for layout rendering."""
    scoped, root_opts, active_args = _serialize_fields(module, preserve_comments=True)
    effective_prefix = module.prefix if module.prefix is not None else (prefix or "")

    data: dict[str, Any] = {}
    if scoped:
        if effective_prefix:
            data[effective_prefix] = scoped
        else:
            data.update(scoped)

    if root_opts:
        data.update(root_opts)

    fragment_name = name or (
        effective_prefix.split(".")[-1]
        if effective_prefix
        else module.__class__.__name__
    )

    doc_description = (
        (module.__doc__ or "").strip().split("\n")[0] if module.__doc__ else ""
    )
    fragment_description = description or doc_description

    options: dict[str, NixValue] = {
        k: v if isinstance(v, NixValue) else NixValue(value=v) for k, v in data.items()
    }

    return NixFragment(
        name=fragment_name,
        description=fragment_description,
        options=options,
        arguments=active_args,
        assets=module.resolve_assets(),
    )


def _emit_value_records(
    val: Any,
    path: OptionPath,
    comment: str | None,
    field_args: frozenset[str],
    source: str | None,
    records: list[OptionRecord],
    root_records: list[OptionRecord],
) -> None:
    """Recursively collects leaf OptionRecord instances from a configured option value."""
    if isinstance(val, NixValue):
        _emit_value_records(
            val.value,
            path,
            combined_comments(comment, val.comment),
            field_args,
            source,
            records,
            root_records,
        )
        return

    if isinstance(val, AnnotatedExpr) and not val.inline:
        _emit_value_records(
            val.value,
            path,
            combined_comments(comment, val.comment),
            field_args,
            source,
            records,
            root_records,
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
        )
        if comment and len(records) > before:
            first = records[before]
            records[before] = OptionRecord(
                path=first.path,
                value=first.value,
                comment=combined_comments(comment, first.comment),
                arguments=first.arguments,
                source=first.source,
            )
        return

    if isinstance(val, dict):
        if not val:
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
                comment=combined_comments(comment, first.comment),
                arguments=first.arguments,
                source=first.source,
            )
        return

    if isinstance(val, (list, tuple, set)):
        list_args: set[str] = set()
        serialized_list = _serialize_value(
            val,
            preserve_comments=False,
            collected_args=list_args,
        )
        if not serialized_list:
            return
        records.append(
            OptionRecord(
                path=path,
                value=serialized_list,
                comment=comment,
                arguments=field_args | frozenset(list_args),
                source=source,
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
        if isinstance(raw_val, NixValue):
            dyn_comment = raw_val.comment
        elif isinstance(raw_val, AnnotatedExpr) and not raw_val.inline:
            dyn_comment = raw_val.comment
        else:
            dyn_comment = None

        meta = get_option_metadata(f)
        merged_comment = combined_comments(meta.comment, dyn_comment)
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
        )

    for asset in assets:
        cfg.add_asset(asset, source=effective_source)

    return cfg
