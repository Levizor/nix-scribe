from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from io import StringIO
from typing import Any

from nix_scribe.export.ast import (
    AttrSetNode,
    BindingNode,
    CommentNode,
    EmptyLineNode,
    LambdaNode,
    NixNode,
)
from nix_scribe.export.exporter import ExportOptions
from nix_scribe.export.expr import (
    AnnotatedExpr,
    CallExpr,
    CommentedExpr,
    InlineComment,
    RawExpr,
    WithExpr,
)
from nix_scribe.export.folder import NixAttrFolder
from nix_scribe.export.ir import (
    SystemConfiguration,
    format_option_path,
    format_segment,
    normalize_literal_segment,
)
from nix_scribe.lib.asset import Asset

AssetPathResolver = Callable[[Asset], str]


def _default_asset_path(asset: Asset) -> str:
    return f"./{asset.target_filename}"


_SIMPLE_ATTRPATH_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_'-]*(?:\.[A-Za-z_][A-Za-z0-9_'-]*)*$"
)
_SIMPLE_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)?$")
_SIMPLE_PATH_RE = re.compile(r"^(?:\.{1,2}/|/)[^\s;()\[\]{}\"']+$")
_SEARCH_PATH_RE = re.compile(r"^<[A-Za-z0-9._+-]+(?:/[A-Za-z0-9._+-]+)*>$")
_DELIM_PAIRS = {"(": ")", "[": "]", "{": "}"}
_CLOSE_TO_OPEN = {close: opener for opener, close in _DELIM_PAIRS.items()}


def escape_nix_string(value: str) -> str:
    """Escapes a Python string as a double-quoted Nix string literal.

    Examples:
        'hello "world"' -> '"hello \\"world\\""'
        'a\\b ${x}'     -> '"a\\\\b \\${x}"'
        'a\\nb'         -> '"a\\nb"'
    """
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("${", "\\${")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _escape_multiline_nix_string(value: str) -> str:
    """Escapes a multiline Python string body for a Nix `'' ... ''` indented string.

    Examples:
        "''"       -> "'''"
        "${var}"   -> '${"$"}{var}'
    """
    return value.replace("''", "'''").replace("${", '${"$"}{')


def _can_render_indented_string(value: str, inner_indent: str) -> bool:
    """Returns True if value can be losslessly represented as a Nix `'' ... ''` string."""
    if "\n" not in value or "\r" in value:
        return False
    if not all(ch == " " for ch in inner_indent):
        return False
    if value.endswith("\n"):
        lines = value.split("\n")[:-1]
    else:
        lines = value.split("\n")
        if value.endswith("'") or not lines[-1].strip(" "):
            return False
    non_blank = [line for line in lines if line.strip(" ")]
    if not non_blank:
        return all(line == "" for line in lines)
    return any(not line.startswith(" ") for line in non_blank)


def _has_single_outer_delimiters(code: str) -> bool:
    """Returns True if code is one balanced `(...)`, `[...]`, or `{...}` expression."""
    if len(code) < 2 or code[0] not in _DELIM_PAIRS:
        return False
    if code[-1] != _DELIM_PAIRS[code[0]]:
        return False

    stack: list[str] = []
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch == '"':
            i += 1
            while i < n:
                if code[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if code[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == "'" and i + 1 < n and code[i + 1] == "'":
            return False
        if ch == "#" or (ch == "/" and i + 1 < n and code[i + 1] == "*"):
            return False
        if ch in _DELIM_PAIRS:
            stack.append(ch)
        elif ch in _CLOSE_TO_OPEN:
            if not stack or stack[-1] != _CLOSE_TO_OPEN[ch]:
                return False
            stack.pop()
            if not stack:
                return i == n - 1
        i += 1
    return False


def _is_simple_nix_atom(code: str) -> bool:
    stripped = code.strip()
    if not stripped:
        return False
    if (
        _SIMPLE_ATTRPATH_RE.fullmatch(stripped)
        or _SIMPLE_NUMBER_RE.fullmatch(stripped)
        or _SIMPLE_PATH_RE.fullmatch(stripped)
        or _SEARCH_PATH_RE.fullmatch(stripped)
    ):
        return True
    return _has_single_outer_delimiters(stripped)


def _needs_atom_parens(value: Any) -> bool:
    """Returns True if value must be parenthesized when used as a Nix call argument or list item."""
    if isinstance(value, (CallExpr, WithExpr, LambdaNode)):
        return True
    if isinstance(value, RawExpr):
        return not _is_simple_nix_atom(value.code)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0:
        return True
    return False


def _is_single_block_comment(text: str) -> bool:
    """Returns True if text is a single self-contained `/* ... */` Nix block comment."""
    return (
        len(text) >= 4
        and text.startswith("/*")
        and text.endswith("*/")
        and "*/" not in text[2:-2]
    )


def _format_inline_comment(text: str) -> str:
    """Formats comment text as a single-line trailing `# ...` or `/* ... */` comment."""
    collapsed = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if not collapsed:
        return ""
    if collapsed.startswith("#") or _is_single_block_comment(collapsed):
        return collapsed
    return f"# {collapsed}"


def _format_block_comment(text: str) -> str:
    """Formats comment text as a safe mid-line `/* ... */` Nix block comment."""
    collapsed = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if not collapsed:
        return ""
    if _is_single_block_comment(collapsed):
        return collapsed
    if collapsed.startswith("#"):
        collapsed = collapsed.lstrip("#").strip()
        if not collapsed:
            return ""
    safe = collapsed.replace("*/", "* /")
    return f"/* {safe} */"


def _unwrap_annotations(value: Any) -> tuple[Any, list[str], list[str]]:
    """Peels outer AnnotatedExpr wrappers into `(inner_value, block_comments, inline_comments)`."""
    block_comments: list[str] = []
    inline_comments: list[str] = []
    current = value
    while isinstance(current, AnnotatedExpr):
        if current.comment:
            if current.inline:
                inline_comments.append(current.comment)
            else:
                block_comments.append(current.comment)
        current = current.value
    return current, block_comments, inline_comments


def _unwrap_binding_value(value: Any) -> tuple[Any, list[str], list[str], bool]:
    """Peels outer AnnotatedExpr and CommentedExpr wrappers on a binding value."""
    block_comments: list[str] = []
    inline_comments: list[str] = []
    commented = False
    current = value
    while True:
        if isinstance(current, AnnotatedExpr):
            if current.comment:
                if current.inline:
                    inline_comments.append(current.comment)
                else:
                    block_comments.append(current.comment)
            current = current.value
        elif isinstance(current, CommentedExpr):
            commented = True
            if current.comment:
                block_comments.append(current.comment)
            current = current.value
        else:
            break
    return current, block_comments, inline_comments, commented


class NixRenderer:
    """Pure Nix AST renderer parameterized by ExportOptions (no global CLI state)."""

    def __init__(
        self,
        options: ExportOptions | None = None,
        asset_path_resolver: AssetPathResolver | None = None,
    ) -> None:
        self.options = options or ExportOptions()
        self._asset_path_resolver = asset_path_resolver or _default_asset_path

    def render_value(self, value: Any, level: int = 0) -> str:
        """Renders any supported Python value, Asset, NixExpr, or AttrSetNode to Nix."""
        buf = StringIO()
        self._write_value(buf, value, level)
        return buf.getvalue()

    def render_nodes(self, nodes: Sequence[NixNode], level: int = 0) -> str:
        """Renders a sequence of NixNode items at the given indentation level."""
        buf = StringIO()
        self._write_nodes(buf, nodes, level)
        return buf.getvalue()

    def render_module(
        self,
        body: Sequence[NixNode],
        *,
        description: str = "",
        arguments: Iterable[str] = (),
        imports: Sequence[str] = (),
        always_function: bool = False,
    ) -> str:
        """Renders a complete NixOS module file with optional header, args, and imports."""
        buf = StringIO()

        if description and self.options.include_comments:
            self._write_comment(buf, description, level=0)

        sorted_args = sorted(set(arguments))
        if sorted_args:
            args_str = ", ".join([*sorted_args, "..."])
            buf.write(f"{{ {args_str} }}:\n")
        elif always_function:
            buf.write("{ ... }:\n")

        inner_nodes: list[NixNode] = []
        if imports:
            inner_nodes.append(
                BindingNode(
                    path=("imports",),
                    value=[RawExpr(imp) for imp in imports],
                )
            )
            if body:
                inner_nodes.append(EmptyLineNode())

        inner_nodes.extend(body)
        self._write_attrset(buf, AttrSetNode(tuple(inner_nodes)), level=0)
        buf.write("\n")
        return buf.getvalue()

    def render_configuration(
        self,
        config: SystemConfiguration,
        *,
        description: str = "",
        imports: Sequence[str] = (),
        include_source_headers: bool = True,
        always_function: bool = False,
    ) -> str:
        """Folds and renders a SystemConfiguration into a complete Nix module string."""
        folder = NixAttrFolder()
        nodes = folder.fold_configuration(
            config,
            flat=self.options.flat,
            include_source_headers=include_source_headers,
        )
        return self.render_module(
            nodes,
            description=description,
            arguments=config.all_arguments(),
            imports=imports,
            always_function=always_function,
        )

    def _indent(self, level: int) -> str:
        return self.options.indent * level

    def _write_comment(self, buf: StringIO, text: str, level: int) -> None:
        if not self.options.include_comments:
            return
        prefix = self._indent(level)
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                buf.write("\n")
            elif stripped.startswith("#") or _is_single_block_comment(stripped):
                buf.write(f"{prefix}{stripped}\n")
            else:
                buf.write(f"{prefix}# {stripped}\n")

    def _write_trailing_comments(self, buf: StringIO, comments: Sequence[str]) -> None:
        if not self.options.include_comments or not comments:
            return
        parts = [
            formatted
            for text in comments
            if (formatted := _format_inline_comment(text))
        ]
        if parts:
            buf.write(f" {' '.join(parts)}")

    def _write_midline_comments(self, buf: StringIO, comments: Sequence[str]) -> None:
        if not self.options.include_comments or not comments:
            return
        parts = [
            formatted for text in comments if (formatted := _format_block_comment(text))
        ]
        if parts:
            buf.write(f" {' '.join(parts)}")

    def _write_commented_binding(
        self,
        buf: StringIO,
        key: str,
        value: Any,
        inline_comments: Sequence[str],
        level: int,
    ) -> None:
        tmp = StringIO()
        tmp.write(f"{key} = ")
        self._write_value(tmp, value, 0)
        tmp.write(";")
        self._write_trailing_comments(tmp, inline_comments)
        prefix = self._indent(level)
        for line in tmp.getvalue().splitlines():
            if line:
                buf.write(f"{prefix}# {line}\n")
            else:
                buf.write(f"{prefix}#\n")

    def _write_nodes(self, buf: StringIO, nodes: Sequence[NixNode], level: int) -> None:
        pending_blank = False
        wrote_any = False

        for node in nodes:
            if isinstance(node, EmptyLineNode):
                if wrote_any:
                    pending_blank = True
                continue

            if isinstance(node, CommentNode):
                if not self.options.include_comments:
                    continue
                if pending_blank:
                    buf.write("\n")
                    pending_blank = False
                self._write_comment(buf, node.text, level)
                wrote_any = True
                continue

            if isinstance(node, BindingNode):
                inner_value, block_comments, inline_comments, value_commented = (
                    _unwrap_binding_value(node.value)
                )
                is_commented = node.commented or value_commented
                if is_commented and not self.options.include_comments:
                    continue
                if pending_blank:
                    buf.write("\n")
                    pending_blank = False
                if node.comment:
                    self._write_comment(buf, node.comment, level)
                for comment in block_comments:
                    self._write_comment(buf, comment, level)
                key = format_option_path(node.path)
                if is_commented:
                    self._write_commented_binding(
                        buf, key, inner_value, inline_comments, level
                    )
                else:
                    buf.write(f"{self._indent(level)}{key} = ")
                    self._write_value(buf, inner_value, level)
                    buf.write(";")
                    self._write_trailing_comments(buf, inline_comments)
                    buf.write("\n")
                wrote_any = True
                continue

            raise TypeError(f"Unsupported NixNode: {type(node)}")

    def _write_attrset(self, buf: StringIO, node: AttrSetNode, level: int) -> None:
        body_buf = StringIO()
        self._write_nodes(body_buf, node.items, level + 1)
        body_text = body_buf.getvalue()
        if not body_text:
            buf.write("{}")
            return
        buf.write("{\n")
        buf.write(body_text)
        buf.write(f"{self._indent(level)}}}")

    def _write_atom(self, buf: StringIO, value: Any, level: int) -> None:
        if isinstance(value, AnnotatedExpr):
            inner, block_comments, inline_comments = _unwrap_annotations(value)
            self._write_atom(buf, inner, level)
            self._write_midline_comments(buf, [*block_comments, *inline_comments])
            return
        needs_parens = _needs_atom_parens(value)
        if needs_parens:
            buf.write("(")
        self._write_value(buf, value, level)
        if needs_parens:
            buf.write(")")

    def _write_value(self, buf: StringIO, value: Any, level: int) -> None:
        if isinstance(value, bool):
            buf.write("true" if value else "false")
            return

        if value is None:
            buf.write("null")
            return

        if isinstance(value, (int, float)):
            buf.write(str(value))
            return

        if isinstance(value, Asset):
            buf.write(self._asset_path_resolver(value))
            return

        if isinstance(value, RawExpr):
            buf.write(value.code)
            return

        if isinstance(value, CallExpr):
            buf.write(value.func)
            for arg in value.args:
                inner_arg, block_comments, inline_comments = _unwrap_annotations(arg)
                buf.write(" ")
                self._write_atom(buf, inner_arg, level)
                self._write_midline_comments(buf, [*block_comments, *inline_comments])
            return

        if isinstance(value, WithExpr):
            buf.write(f"with {value.scope}; ")
            self._write_value(buf, value.body, level)
            return

        if isinstance(value, AnnotatedExpr):
            inner, block_comments, inline_comments = _unwrap_annotations(value)
            self._write_value(buf, inner, level)
            self._write_midline_comments(buf, [*block_comments, *inline_comments])
            return

        if isinstance(value, CommentedExpr):
            if self.options.include_comments:
                inner, _, inline_comments, _ = _unwrap_binding_value(value)
                tmp = StringIO()
                self._write_value(tmp, inner, 0)
                self._write_trailing_comments(tmp, inline_comments)
                prefix = self._indent(level)
                lines = tmp.getvalue().splitlines()
                buf.write(
                    "\n".join(
                        f"{prefix}# {line}" if line else f"{prefix}#" for line in lines
                    )
                )
            return

        if isinstance(value, InlineComment):
            if self.options.include_comments:
                formatted = _format_inline_comment(value.text)
                if formatted:
                    buf.write(formatted)
            return

        if isinstance(value, AttrSetNode):
            self._write_attrset(buf, value, level)
            return

        if isinstance(value, LambdaNode):
            if value.attrset_pattern:
                parts = list(value.params)
                if value.ellipsis:
                    parts.append("...")
                pattern = f"{{ {', '.join(parts)} }}" if parts else "{}"
                prefix = f"{value.at_name}@" if value.at_name else ""
                header = f"{prefix}{pattern}: "
            else:
                if value.at_name:
                    raise ValueError(
                        "at_name is only supported for attrset-pattern Nix lambdas."
                    )
                if len(value.params) != 1:
                    raise ValueError(
                        "Simple Nix lambdas require exactly one parameter."
                    )
                header = f"{value.params[0]}: "
            buf.write(header)
            self._write_value(buf, value.body, level)
            return

        if isinstance(value, str):
            inner_indent = self._indent(level + 1)
            if _can_render_indented_string(value, inner_indent):
                escaped = _escape_multiline_nix_string(value)
                buf.write("''\n")
                if value.endswith("\n"):
                    for line in escaped.split("\n")[:-1]:
                        if line:
                            buf.write(f"{inner_indent}{line}\n")
                        else:
                            buf.write("\n")
                    buf.write(f"{self._indent(level)}''")
                else:
                    rendered_lines = [
                        f"{inner_indent}{line}" if line else ""
                        for line in escaped.split("\n")
                    ]
                    buf.write("\n".join(rendered_lines))
                    buf.write("''")
            else:
                buf.write(escape_nix_string(value))
            return

        if isinstance(value, dict):
            if not value:
                buf.write("{}")
                return
            body_buf = StringIO()
            for k, v in value.items():
                inner_v, block_comments, inline_comments, is_commented = (
                    _unwrap_binding_value(v)
                )
                if is_commented and not self.options.include_comments:
                    continue
                for comment in block_comments:
                    self._write_comment(body_buf, comment, level + 1)
                key = format_segment(normalize_literal_segment(str(k)))
                if is_commented:
                    self._write_commented_binding(
                        body_buf, key, inner_v, inline_comments, level + 1
                    )
                else:
                    body_buf.write(f"{self._indent(level + 1)}{key} = ")
                    self._write_value(body_buf, inner_v, level + 1)
                    body_buf.write(";")
                    self._write_trailing_comments(body_buf, inline_comments)
                    body_buf.write("\n")
            body_text = body_buf.getvalue()
            if not body_text:
                buf.write("{}")
                return
            buf.write("{\n")
            buf.write(body_text)
            buf.write(f"{self._indent(level)}}}")
            return

        if isinstance(value, (list, tuple)):
            items = [
                item
                for item in value
                if not (
                    isinstance(item, InlineComment)
                    and not self.options.include_comments
                )
            ]
            if not items:
                buf.write("[]")
                return
            buf.write("[\n")
            inner_indent = self._indent(level + 1)
            for item in items:
                if isinstance(item, InlineComment):
                    self._write_comment(buf, item.text, level + 1)
                else:
                    inner_item, block_comments, inline_comments = _unwrap_annotations(
                        item
                    )
                    for comment in block_comments:
                        self._write_comment(buf, comment, level + 1)
                    buf.write(inner_indent)
                    self._write_atom(buf, inner_item, level + 1)
                    self._write_trailing_comments(buf, inline_comments)
                    buf.write("\n")
            buf.write(f"{self._indent(level)}]")
            return

        raise TypeError(f"Cannot render value of type {type(value)} to Nix")
