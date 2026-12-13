from __future__ import annotations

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


@dataclass(frozen=True)
class CommentedExpr(NixExpr):
    """A Nix option value rendered as a commented-out binding (`# opt = ...;`)."""

    value: Any
    comment: str | None = None


def nix_raw(code: str) -> RawExpr:
    return RawExpr(code)


def nix_call(func: str, *args: Any) -> CallExpr:
    return CallExpr(func=func, args=args)


def nix_with_expr(scope: str, body: Any) -> WithExpr:
    return WithExpr(scope=scope, body=body)


def nix_annotated(value: Any, comment: str, *, inline: bool = False) -> AnnotatedExpr:
    return AnnotatedExpr(value=value, comment=comment, inline=inline)


def nix_commented(value: Any, comment: str | None = None) -> CommentedExpr:
    return CommentedExpr(value=value, comment=comment)


def collect_expr_assets(val: Any) -> list[Asset]:
    """Recursively collects all Asset instances referenced inside active values or NixExprs in deterministic order.

    CommentedExpr nodes are skipped so commented-out options do not emit unused assets.
    """
    collected: list[Asset] = []

    def _walk(node: Any) -> None:
        if isinstance(node, CommentedExpr):
            return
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
        elif isinstance(node, dict):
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
