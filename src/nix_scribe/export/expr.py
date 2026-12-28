from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from nix_scribe.lib.asset import Asset


class NixExpr:
    """Base class for structured Nix expression leaf values (not str subclasses)."""


@dataclass(frozen=True)
class RawExpr(NixExpr):
    """Arbitrary Nix expression emitted verbatim (e.g. 'pkgs.zsh', 'if ... then ... else ...')."""

    code: str


@dataclass(frozen=True)
class CallExpr(NixExpr):
    """Structured Nix function call whose arguments may include Assets or nested values."""

    func: str
    args: tuple[Any, ...] = ()


@dataclass(frozen=True)
class WithExpr(NixExpr):
    """Structured Nix 'with <scope>; <body>' expression."""

    scope: str
    body: Any


@dataclass(frozen=True)
class InlineComment(NixExpr):
    """Standalone comment entry inside a Nix list or block."""

    text: str


@dataclass(frozen=True)
class AnnotatedExpr(NixExpr):
    """A Nix value paired with a dynamic comment (block above option, or inline trailing)."""

    value: Any
    comment: str
    inline: bool = False
    commented: bool = False


def nix_raw(code: str) -> RawExpr:
    return RawExpr(code)


def nix_call(func: str, *args: Any) -> CallExpr:
    return CallExpr(func=func, args=args)


def nix_with_expr(scope: str, body: Any) -> WithExpr:
    return WithExpr(scope=scope, body=body)


def nix_annotated(
    value: Any,
    comment: str,
    *,
    inline: bool = False,
    commented: bool = False,
) -> AnnotatedExpr:
    return AnnotatedExpr(
        value=value, comment=comment, inline=inline, commented=commented
    )


def unwrap_annotated(
    val: Any, *, include_inline: bool = False
) -> tuple[Any, list[str], list[str], bool]:
    """Peels nested AnnotatedExpr wrappers into (inner, block_comments, inline_comments, commented)."""
    block_comments: list[str] = []
    inline_comments: list[str] = []
    commented = False
    current = val
    while isinstance(current, AnnotatedExpr):
        if current.inline and not include_inline:
            break
        if current.comment:
            if current.inline:
                inline_comments.append(current.comment)
            else:
                block_comments.append(current.comment)
        commented = commented or current.commented
        current = current.value
    return current, block_comments, inline_comments, commented


def collect_expr_assets(val: Any) -> list[Asset]:
    """Recursively collects all Asset instances referenced inside a value or NixExpr in deterministic order."""
    collected: list[Asset] = []

    def _walk(node: Any) -> None:
        if isinstance(node, Asset):
            if node not in collected:
                collected.append(node)
        elif isinstance(node, CallExpr):
            for arg in node.args:
                _walk(arg)
        elif isinstance(node, WithExpr):
            _walk(node.body)
        elif isinstance(node, AnnotatedExpr):
            _walk(node.value)
        elif isinstance(node, Mapping):
            for v in node.values():
                _walk(v)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _walk(item)
        elif isinstance(node, (set, frozenset)):
            sub: list[Asset] = []
            for item in node:
                for asset in collect_expr_assets(item):
                    if asset not in sub:
                        sub.append(asset)
            for asset in sorted(sub, key=lambda a: a.target_filename):
                if asset not in collected:
                    collected.append(asset)

    _walk(val)
    return collected
