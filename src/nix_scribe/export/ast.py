from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from nix_scribe.export.ir import OptionPath


class NixNode:
    """Base class for structured Nix document AST nodes."""


@dataclass(frozen=True)
class CommentNode(NixNode):
    """A standalone `# ...` comment block in a Nix document."""

    text: str


@dataclass(frozen=True)
class EmptyLineNode(NixNode):
    """A blank separator line between sections or bindings."""


@dataclass(frozen=True)
class AttrSetNode(NixNode):
    """A Nix `{ ... }` attribute set containing ordered child nodes."""

    items: tuple[NixNode, ...] = ()


@dataclass(frozen=True)
class BindingNode(NixNode):
    """A Nix attribute binding (`a.b = <value>;`) with optional header comment."""

    path: OptionPath
    value: Any
    comment: str | None = None
    commented: bool = False


@dataclass(frozen=True)
class LambdaNode(NixNode):
    """A Nix function expression (`{ a, b, ... }: <body>`, `inputs@{ ... }: <body>`, or `x: <body>`)."""

    params: tuple[str, ...]
    body: Any
    ellipsis: bool = True
    attrset_pattern: bool = True
    at_name: str | None = None
