from __future__ import annotations

import json
import keyword
import re
from dataclasses import dataclass, field
from typing import Any

from nix_scribe.lib.nix_module import UNSET, NixModule
from nix_scribe_tools.gen.types import map_nix_type
from nix_scribe_tools.nixpkgs_data import extract_option_default

DEFAULT_MIN_SUBMODULE_OPTIONS = 3
RESERVED_FIELD_NAMES = frozenset(
    name for name in dir(NixModule) if not name.startswith("_")
)

_WILDCARD_SPECS: dict[str, tuple[str, str, str]] = {
    "<name>": ("Entry", "dict[str, {cls}]", "dict[str, Any]"),
    "*": ("Item", "list[{cls}]", "list[dict[str, Any]]"),
}


@dataclass
class _OptionNode:
    name: str
    option_meta: dict[str, Any] | None = None
    children: dict[str, _OptionNode] = field(default_factory=dict)


def _to_pascal_case(name: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", name) if p]
    if not parts:
        return "Module"
    return "".join(p[0].upper() + p[1:] for p in parts)


def _to_field_name(nix_name: str) -> tuple[str, bool]:
    sanitized = re.sub(r"[^a-zA-Z0-9_]", "_", nix_name)
    if not sanitized or sanitized[0].isdigit():
        sanitized = f"_{sanitized}"
    if keyword.iskeyword(sanitized) or sanitized in RESERVED_FIELD_NAMES:
        sanitized = f"{sanitized}_"
    return sanitized, sanitized != nix_name


def _first_sentence(description: str | None) -> str | None:
    if not description:
        return None
    cleaned = " ".join(
        line.strip() for line in description.splitlines() if line.strip()
    )
    if not cleaned:
        return None
    cleaned = re.sub(r"\{[a-z]+\}`([^`]+)`", r"\1", cleaned)
    if len(cleaned) > 100:
        cleaned = cleaned[:97].rstrip() + "..."
    return cleaned


def _build_option_tree(prefix: str, options: dict[str, dict[str, Any]]) -> _OptionNode:
    root = _OptionNode(name=prefix)
    dot_prefix = f"{prefix}."

    for key, meta in sorted(options.items()):
        if meta.get("readOnly"):
            continue
        if key == prefix:
            root.option_meta = meta
            continue
        if not key.startswith(dot_prefix):
            continue

        rel = key[len(dot_prefix) :]
        parts = rel.split(".")
        if any(p == "_module" for p in parts):
            continue

        curr = root
        for part in parts:
            curr = curr.children.setdefault(part, _OptionNode(name=part))
        curr.option_meta = meta

    return root


def _is_open_submodule(meta: dict[str, Any] | None) -> bool:
    if not meta:
        return False
    return str(meta.get("type", "")).strip().startswith("open submodule")


def _collect_flattenable_leaves(
    node: _OptionNode,
    path_parts: list[str],
) -> list[tuple[str, _OptionNode]] | None:
    """Collects leaf options from a static namespace subtree, or None if it contains wildcards."""
    leaves: list[tuple[str, _OptionNode]] = []
    for seg, child in node.children.items():
        if seg in ("<name>", "*"):
            return None
        next_parts = [*path_parts, seg]
        if _is_open_submodule(child.option_meta) or not child.children:
            if child.option_meta is not None:
                leaves.append((".".join(next_parts), child))
        else:
            nested = _collect_flattenable_leaves(child, next_parts)
            if nested is None:
                return None
            leaves.extend(nested)
    return leaves


def _format_option_call(
    *,
    explicit_path: str | None = None,
    inline: bool = False,
    requires_pkgs: bool = False,
    comment: str | None = None,
    nix_default: Any = UNSET,
) -> str:
    args: list[str] = []
    if explicit_path is not None:
        args.append(json.dumps(explicit_path))
    if inline:
        args.append("inline=True")
    if requires_pkgs:
        args.append('arguments={"pkgs"}')
    if nix_default is not UNSET:
        args.append(f"nix_default={nix_default!r}")
    if comment:
        args.append(f"comment={json.dumps(comment)}")
    return f"option({', '.join(args)})"


class _ClassFields:
    """Tracks field lines and deduplicated Python field names for a single NixModule class."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._used: set[str] = set()

    def add(
        self,
        nix_path: str,
        type_annotation: str,
        *,
        inline: bool = False,
        requires_pkgs: bool = False,
        comment: str | None = None,
        nix_default: Any = UNSET,
    ) -> None:
        py_name, needs_path = _to_field_name(nix_path)
        base = py_name
        counter = 2
        while py_name in self._used:
            py_name = f"{base}_{counter}"
            needs_path = True
            counter += 1
        self._used.add(py_name)

        explicit_path = None if inline or not needs_path else nix_path
        opt_call = _format_option_call(
            explicit_path=explicit_path,
            inline=inline,
            requires_pkgs=requires_pkgs,
            comment=comment,
            nix_default=nix_default,
        )
        self.lines.append(f"    {py_name}: {type_annotation} = {opt_call}")


class _ModuleEmitter:
    """Walks an _OptionNode tree bottom-up and emits formatted NixModule source."""

    def __init__(
        self,
        prefix: str,
        root_class_name: str,
        *,
        max_depth: int | None,
        min_submodule_options: int,
        include_comments: bool,
    ) -> None:
        self.prefix = prefix
        self.root_class_name = root_class_name
        self.max_depth = max_depth
        self.min_submodule_options = min_submodule_options
        self.include_comments = include_comments
        self.emitted_classes: list[str] = []
        self.used_names: set[str] = {root_class_name}
        self.uses_any = False

    def emit(self, tree: _OptionNode) -> str:
        if not self._emit_class(tree, self.root_class_name, depth=1, is_root=True):
            raise ValueError(
                f"No options generated for prefix '{self.prefix}' "
                "(try increasing --max-depth)."
            )

        header_lines: list[str] = []
        if self.uses_any:
            header_lines.extend(["from typing import Any", ""])
        header_lines.append("from nix_scribe.lib.nix_module import NixModule, option")
        return (
            "\n".join(header_lines)
            + "\n\n\n"
            + "\n\n\n".join(self.emitted_classes)
            + "\n"
        )

    def _allocate_class_name(
        self, parent_name: str, segment: str, suffix: str = ""
    ) -> str:
        seg_part = _to_pascal_case(segment) if segment else ""
        candidate = f"{parent_name}{seg_part}{suffix}"
        if candidate not in self.used_names:
            self.used_names.add(candidate)
            return candidate
        counter = 2
        while f"{candidate}{counter}" in self.used_names:
            counter += 1
        final = f"{candidate}{counter}"
        self.used_names.add(final)
        return final

    def _comment_for(self, meta: dict[str, Any] | None) -> str | None:
        if not self.include_comments or not meta:
            return None
        return _first_sentence(meta.get("description"))

    def _at_depth_limit(self, depth: int) -> bool:
        return self.max_depth is not None and depth >= self.max_depth

    def _emit_leaf(
        self,
        cls_fields: _ClassFields,
        nix_path: str,
        meta: dict[str, Any],
        *,
        in_wildcard: bool = False,
    ) -> None:
        mapped = map_nix_type(meta.get("type", ""))
        self.uses_any = self.uses_any or mapped.requires_any
        nix_default: Any = UNSET
        if not in_wildcard:
            default_val = extract_option_default(meta)
            if default_val is not None:
                nix_default = default_val
        cls_fields.add(
            nix_path,
            mapped.annotation,
            requires_pkgs=mapped.requires_pkgs,
            comment=self._comment_for(meta),
            nix_default=nix_default,
        )

    def _emit_wildcard_field(
        self,
        cls_fields: _ClassFields,
        cls_name: str,
        seg: str,
        child: _OptionNode,
        wildcard: str,
        depth: int,
    ) -> None:
        suffix, container_tpl, fallback_type = _WILDCARD_SPECS[wildcard]
        comment = self._comment_for(child.option_meta)

        if self._at_depth_limit(depth):
            if child.option_meta is not None:
                self.uses_any = True
                cls_fields.add(seg, fallback_type, comment=comment)
            return

        sub_cls = self._allocate_class_name(cls_name, seg, suffix)
        if self._emit_class(
            child.children[wildcard], sub_cls, depth + 1, in_wildcard=True
        ):
            cls_fields.add(seg, container_tpl.format(cls=sub_cls), comment=comment)

    def _emit_namespace(
        self,
        cls_fields: _ClassFields,
        cls_name: str,
        seg: str,
        child: _OptionNode,
        depth: int,
        *,
        in_wildcard: bool = False,
    ) -> None:
        if self._at_depth_limit(depth):
            if child.option_meta is not None:
                self._emit_leaf(
                    cls_fields, seg, child.option_meta, in_wildcard=in_wildcard
                )
            return

        leaves = _collect_flattenable_leaves(child, [seg])
        if leaves is not None and len(leaves) < self.min_submodule_options:
            for leaf_path, leaf_node in leaves:
                if leaf_node.option_meta is not None:
                    self._emit_leaf(
                        cls_fields,
                        leaf_path,
                        leaf_node.option_meta,
                        in_wildcard=in_wildcard,
                    )
            return

        sub_cls = self._allocate_class_name(cls_name, seg)
        if self._emit_class(child, sub_cls, depth + 1, in_wildcard=in_wildcard):
            cls_fields.add(seg, sub_cls, comment=self._comment_for(child.option_meta))

    def _emit_class(
        self,
        node: _OptionNode,
        cls_name: str,
        depth: int,
        *,
        is_root: bool = False,
        in_wildcard: bool = False,
    ) -> bool:
        cls_fields = _ClassFields()

        if is_root and list(node.children.keys()) == ["<name>"]:
            entry_cls = self._allocate_class_name(cls_name, "", "Entry")
            if self._emit_class(
                node.children["<name>"], entry_cls, depth + 1, in_wildcard=True
            ):
                cls_fields.add(
                    self.prefix.split(".")[-1],
                    f"dict[str, {entry_cls}]",
                    inline=True,
                )
        else:
            for seg, child in sorted(
                node.children.items(),
                key=lambda item: (item[0] != "enable", item[0]),
            ):
                if seg in _WILDCARD_SPECS:
                    continue
                if _is_open_submodule(child.option_meta) and child.option_meta:
                    self._emit_leaf(
                        cls_fields, seg, child.option_meta, in_wildcard=in_wildcard
                    )
                elif "<name>" in child.children:
                    self._emit_wildcard_field(
                        cls_fields, cls_name, seg, child, "<name>", depth
                    )
                elif "*" in child.children:
                    self._emit_wildcard_field(
                        cls_fields, cls_name, seg, child, "*", depth
                    )
                elif child.children:
                    self._emit_namespace(
                        cls_fields,
                        cls_name,
                        seg,
                        child,
                        depth,
                        in_wildcard=in_wildcard,
                    )
                elif child.option_meta is not None:
                    self._emit_leaf(
                        cls_fields, seg, child.option_meta, in_wildcard=in_wildcard
                    )

        if not cls_fields.lines:
            return False

        header = (
            f'class {cls_name}(NixModule, prefix="{self.prefix}"):'
            if is_root
            else f"class {cls_name}(NixModule):"
        )
        lines = [header]
        if is_root:
            doc = _first_sentence(
                node.option_meta.get("description") if node.option_meta else None
            )
            doc_text = (doc or f"{self.prefix} configuration").replace(
                '"""', '\\"\\"\\"'
            )
            lines.append(f'    """{doc_text}"""')
            lines.append("")
        lines.extend(cls_fields.lines)
        self.emitted_classes.append("\n".join(lines))
        return True


def generate_module_source(
    prefix: str,
    options: dict[str, dict[str, Any]],
    *,
    class_name: str | None = None,
    max_depth: int | None = None,
    min_submodule_options: int = DEFAULT_MIN_SUBMODULE_OPTIONS,
    include_comments: bool = False,
) -> str:
    """Generates formatted Python source defining NixModule contract classes for a prefix."""
    tree = _build_option_tree(prefix, options)
    if tree.option_meta is None and not tree.children:
        raise ValueError(f"No writable NixOS options found under prefix '{prefix}'.")

    emitter = _ModuleEmitter(
        prefix,
        class_name or _to_pascal_case(prefix.split(".")[-1]),
        max_depth=max_depth,
        min_submodule_options=min_submodule_options,
        include_comments=include_comments,
    )
    return emitter.emit(tree)
