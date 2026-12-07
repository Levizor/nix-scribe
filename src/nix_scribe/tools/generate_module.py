from __future__ import annotations

import json
import keyword
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import typer

from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.nixpkgs_data import DEFAULT_CHANNEL, NixpkgsOptionsIndex

app = typer.Typer(
    name="nix-scribe-gen",
    help="Scaffold NixModule contract classes from NixOS options.json.",
    add_completion=False,
)

DEFAULT_MIN_SUBMODULE_OPTIONS = 3
RESERVED_FIELD_NAMES = frozenset(
    name for name in dir(NixModule) if not name.startswith("_")
)


@dataclass(frozen=True)
class MappedType:
    """Mapped Python type information derived from a NixOS option type description."""

    annotation: str
    requires_any: bool = False
    requires_pkgs: bool = False


@dataclass(frozen=True)
class OptionSummary:
    """Structured metadata summary for a single NixOS option."""

    path: str
    type: str
    default: str | None = None
    example: str | None = None
    description: str | None = None
    read_only: bool = False
    declarations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "type": self.type,
            "default": self.default,
            "example": self.example,
            "description": self.description,
            "read_only": self.read_only,
            "declarations": list(self.declarations),
        }


@dataclass(frozen=True)
class PrefixInspection:
    """Inspection report for all NixOS options under a given prefix."""

    prefix: str
    declarations: tuple[str, ...]
    options: tuple[OptionSummary, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "prefix": self.prefix,
            "option_count": len(self.options),
            "declarations": list(self.declarations),
            "options": [opt.to_dict() for opt in self.options],
        }


@dataclass
class _OptionNode:
    name: str
    option_meta: dict[str, Any] | None = None
    children: dict[str, _OptionNode] = field(default_factory=dict)


def _strip_outer_parens(text: str) -> str:
    text = text.strip()
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        balanced = True
        for i, ch in enumerate(text):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(text) - 1:
                    balanced = False
                    break
        if balanced and depth == 0:
            text = text[1:-1].strip()
        else:
            break
    return text


def _split_top_level_or(text: str) -> list[str]:
    """Splits a NixOS type string on top-level ' or ' outside parentheses and quotes."""
    parts: list[str] = []
    depth = 0
    in_quotes = False
    start = 0
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        if ch == "\\" and in_quotes:
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and text.startswith(" or ", i):
                parts.append(text[start:i].strip())
                i += 4
                start = i
                continue
        i += 1

    parts.append(text[start:].strip())
    return [p for p in parts if p]


def map_nix_type(nix_type: str) -> MappedType:
    """Maps a NixOS options.json type description to a presence-driven Python type."""
    t = _strip_outer_parens(nix_type)
    t = t.removesuffix(" convertible to it").removesuffix(
        ", not containing newlines or colons"
    )
    t = _strip_outer_parens(t)
    if not t:
        return MappedType("Any", requires_any=True)

    union_parts = _split_top_level_or(t)
    if len(union_parts) > 1:
        non_null = [p for p in union_parts if p != "null"]
        if not non_null:
            return MappedType("Any", requires_any=True)
        mapped_parts = [map_nix_type(p) for p in non_null]
        requires_pkgs = any(m.requires_pkgs for m in mapped_parts)
        if any(m.annotation == "Any" for m in mapped_parts):
            return MappedType("Any", requires_any=True, requires_pkgs=requires_pkgs)
        unique = list(dict.fromkeys(m.annotation for m in mapped_parts))
        return MappedType(
            " | ".join(unique),
            requires_any=any(m.requires_any for m in mapped_parts),
            requires_pkgs=requires_pkgs,
        )

    if t.startswith("list of "):
        inner = map_nix_type(t[len("list of ") :])
        return MappedType(
            f"list[{inner.annotation}]",
            requires_any=inner.requires_any,
            requires_pkgs=inner.requires_pkgs,
        )

    if t.startswith("open submodule"):
        return MappedType("dict[str, Any]", requires_any=True)

    for attrs_prefix in ("attribute set of ", "lazy attribute set of "):
        if t.startswith(attrs_prefix):
            rest = _strip_outer_parens(t[len(attrs_prefix) :])
            if rest in ("anything", "submodule") or "atom" in rest or "JSON" in rest:
                return MappedType("dict[str, Any]", requires_any=True)
            inner = map_nix_type(rest)
            return MappedType(
                f"dict[str, {inner.annotation}]",
                requires_any=inner.requires_any,
                requires_pkgs=inner.requires_pkgs,
            )

    if t == "boolean":
        return MappedType("bool")

    if t == "package":
        return MappedType("Any", requires_any=True, requires_pkgs=True)

    if t in ("attribute set", "JSON value", "TOML value", "YAML value"):
        return MappedType("dict[str, Any]", requires_any=True)

    if "floating point" in t or t == "float":
        return MappedType("float")

    if "integer" in t or t == "port":
        return MappedType("int")

    if t in ("string", "path", "absolute path") or t.startswith(
        (
            "string ",
            "strings concatenated",
            "single-line string",
            "(optionally newline-terminated)",
            "non-empty string",
            "path ",
            "absolute path ",
            "one of ",
        )
    ):
        return MappedType("str")

    return MappedType("Any", requires_any=True)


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
) -> str:
    args: list[str] = []
    if explicit_path is not None:
        args.append(json.dumps(explicit_path))
    if inline:
        args.append("inline=True")
    if requires_pkgs:
        args.append('arguments={"pkgs"}')
    if comment:
        args.append(f"comment={json.dumps(comment)}")
    return f"option({', '.join(args)})"


_WILDCARD_SPECS: dict[str, tuple[str, str, str]] = {
    "<name>": ("Entry", "dict[str, {cls}]", "dict[str, Any]"),
    "*": ("Item", "list[{cls}]", "list[dict[str, Any]]"),
}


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
        self, cls_fields: _ClassFields, nix_path: str, meta: dict[str, Any]
    ) -> None:
        mapped = map_nix_type(meta.get("type", ""))
        self.uses_any = self.uses_any or mapped.requires_any
        cls_fields.add(
            nix_path,
            mapped.annotation,
            requires_pkgs=mapped.requires_pkgs,
            comment=self._comment_for(meta),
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
        if self._emit_class(child.children[wildcard], sub_cls, depth + 1):
            cls_fields.add(seg, container_tpl.format(cls=sub_cls), comment=comment)

    def _emit_namespace(
        self,
        cls_fields: _ClassFields,
        cls_name: str,
        seg: str,
        child: _OptionNode,
        depth: int,
    ) -> None:
        if self._at_depth_limit(depth):
            if child.option_meta is not None:
                self._emit_leaf(cls_fields, seg, child.option_meta)
            return

        leaves = _collect_flattenable_leaves(child, [seg])
        if leaves is not None and len(leaves) < self.min_submodule_options:
            for leaf_path, leaf_node in leaves:
                if leaf_node.option_meta is not None:
                    self._emit_leaf(cls_fields, leaf_path, leaf_node.option_meta)
            return

        sub_cls = self._allocate_class_name(cls_name, seg)
        if self._emit_class(child, sub_cls, depth + 1):
            cls_fields.add(seg, sub_cls, comment=self._comment_for(child.option_meta))

    def _emit_class(
        self,
        node: _OptionNode,
        cls_name: str,
        depth: int,
        *,
        is_root: bool = False,
    ) -> bool:
        cls_fields = _ClassFields()

        if is_root and list(node.children.keys()) == ["<name>"]:
            entry_cls = self._allocate_class_name(cls_name, "", "Entry")
            if self._emit_class(node.children["<name>"], entry_cls, depth + 1):
                cls_fields.add(
                    self.prefix.split(".")[-1],
                    f"dict[str, {entry_cls}]",
                    inline=True,
                )
        else:
            for seg, child in node.children.items():
                if seg in _WILDCARD_SPECS:
                    continue
                if _is_open_submodule(child.option_meta) and child.option_meta:
                    self._emit_leaf(cls_fields, seg, child.option_meta)
                elif "<name>" in child.children:
                    self._emit_wildcard_field(
                        cls_fields, cls_name, seg, child, "<name>", depth
                    )
                elif "*" in child.children:
                    self._emit_wildcard_field(
                        cls_fields, cls_name, seg, child, "*", depth
                    )
                elif child.children:
                    self._emit_namespace(cls_fields, cls_name, seg, child, depth)
                elif child.option_meta is not None:
                    self._emit_leaf(cls_fields, seg, child.option_meta)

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


def _extract_nix_value_text(raw: Any) -> str | None:
    """Extracts readable Nix text from options.json default/example values."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        text = raw.get("text")
        if isinstance(text, str):
            cleaned = text.strip()
            return cleaned or None
        return json.dumps(raw)
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    return json.dumps(raw)


def _extract_declarations(meta: dict[str, Any]) -> tuple[str, ...]:
    raw_decls = meta.get("declarations")
    if not isinstance(raw_decls, list):
        return ()
    seen: list[str] = []
    for item in raw_decls:
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            val = str(item.get("name") or item.get("url") or "").strip()
        else:
            continue
        if val and val not in seen:
            seen.append(val)
    return tuple(seen)


def _clean_description(description: str | None) -> str | None:
    if not description:
        return None
    cleaned = " ".join(
        line.strip() for line in description.splitlines() if line.strip()
    )
    if not cleaned:
        return None
    return re.sub(r"\{[a-z]+\}`([^`]+)`", r"\1", cleaned)


def inspect_prefix(
    prefix: str,
    options: dict[str, dict[str, Any]],
) -> PrefixInspection:
    """Builds a structured metadata inspection report for NixOS options under a prefix."""
    dot_prefix = f"{prefix}."
    summaries: list[OptionSummary] = []
    all_decls: list[str] = []

    for key, meta in sorted(options.items()):
        if key != prefix and not key.startswith(dot_prefix):
            continue
        rel_parts = (
            key[len(dot_prefix) :].split(".") if key.startswith(dot_prefix) else []
        )
        if any(p == "_module" for p in rel_parts):
            continue

        decls = _extract_declarations(meta)
        for d in decls:
            if d not in all_decls:
                all_decls.append(d)

        default_text = _extract_nix_value_text(
            meta.get("default") if "default" in meta else meta.get("defaultText")
        )
        example_text = _extract_nix_value_text(meta.get("example"))

        summaries.append(
            OptionSummary(
                path=key,
                type=str(meta.get("type", "")),
                default=default_text,
                example=example_text,
                description=_clean_description(meta.get("description")),
                read_only=bool(meta.get("readOnly", False)),
                declarations=decls,
            )
        )

    if not summaries:
        raise ValueError(f"No NixOS options found under prefix '{prefix}'.")

    return PrefixInspection(
        prefix=prefix,
        declarations=tuple(all_decls),
        options=tuple(summaries),
    )


def _format_multiline_field(label: str, value: str) -> list[str]:
    if "\n" not in value:
        return [f"  {label}: {value}"]
    lines = [f"  {label}:"]
    for line in value.splitlines():
        lines.append(f"    {line}" if line else "")
    return lines


def format_inspection_text(report: PrefixInspection) -> str:
    """Formats a PrefixInspection as concise human- and agent-readable plain text."""
    lines: list[str] = [
        f"Prefix: {report.prefix} ({len(report.options)} options)",
    ]
    if report.declarations:
        lines.append("Declarations:")
        for decl in report.declarations:
            lines.append(f"  - {decl}")

    for opt in report.options:
        lines.append("")
        suffix = " [readOnly]" if opt.read_only else ""
        lines.append(f"{opt.path}{suffix}")
        if opt.type:
            lines.append(f"  type: {opt.type}")
        if opt.default is not None:
            lines.extend(_format_multiline_field("default", opt.default))
        if opt.example is not None:
            lines.extend(_format_multiline_field("example", opt.example))
        if opt.description:
            lines.append(f"  description: {opt.description}")

    return "\n".join(lines) + "\n"


def format_inspection_json(report: PrefixInspection) -> str:
    """Formats a PrefixInspection as indented JSON."""
    return json.dumps(report.to_dict(), indent=2) + "\n"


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


@app.command()
def main(
    prefix: Annotated[
        str,
        typer.Argument(
            help="NixOS option prefix to scaffold (e.g. virtualisation.docker, boot.tmp)"
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Write generated module to this file path"),
    ] = None,
    class_name: Annotated[
        str | None,
        typer.Option("--class-name", help="Override root NixModule class name"),
    ] = None,
    channel: Annotated[
        str,
        typer.Option("--channel", help="NixOS channel for options.json"),
    ] = DEFAULT_CHANNEL,
    max_depth: Annotated[
        int | None,
        typer.Option("--max-depth", min=1, help="Maximum submodule nesting depth"),
    ] = None,
    min_submodule_options: Annotated[
        int,
        typer.Option(
            "--min-submodule-options",
            min=1,
            help="Minimum leaf options required to emit a separate static submodule class",
        ),
    ] = DEFAULT_MIN_SUBMODULE_OPTIONS,
    comments: Annotated[
        bool,
        typer.Option(
            "--comments/--no-comments",
            help="Include short option descriptions as option comments",
        ),
    ] = False,
    force_refresh: Annotated[
        bool,
        typer.Option("--refresh", help="Force re-downloading options.json"),
    ] = False,
    inspect: Annotated[
        bool,
        typer.Option(
            "--inspect",
            help="Inspect NixOS option metadata and declarations instead of scaffolding code",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Emit JSON output (requires --inspect)",
        ),
    ] = False,
) -> None:
    """Generates a NixModule contract or inspects option metadata from NixOS options.json."""
    if json_output and not inspect:
        raise typer.BadParameter("--json can only be used with --inspect")

    index = NixpkgsOptionsIndex.from_channel(channel, force_refresh=force_refresh)
    matched = index.by_prefix(prefix)

    try:
        if inspect:
            report = inspect_prefix(prefix, matched)
            rendered = (
                format_inspection_json(report)
                if json_output
                else format_inspection_text(report)
            )
        else:
            rendered = generate_module_source(
                prefix,
                matched,
                class_name=class_name,
                max_depth=max_depth,
                min_submodule_options=min_submodule_options,
                include_comments=comments,
            )
    except ValueError as e:
        typer.secho(f"Error: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from e

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
        typer.echo(f"Wrote {output}")
    else:
        typer.echo(rendered, nl=False)


if __name__ == "__main__":
    app()
