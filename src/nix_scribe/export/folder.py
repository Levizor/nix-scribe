from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from nix_scribe.export.ast import (
    AttrSetNode,
    BindingNode,
    CommentNode,
    EmptyLineNode,
    NixNode,
)
from nix_scribe.export.ir import (
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    format_option_path,
)


@dataclass
class _TrieNode:
    children: dict[str, _TrieNode] = field(default_factory=dict)
    leaf: OptionRecord | None = None


def _record_comment(record: OptionRecord) -> str | None:
    parts = [
        f"FIXME: Conflict! '{c.source}' attempted to set '{c.rejected_value}'"
        for c in record.conflicts
    ]
    if record.comment:
        parts.append(record.comment)
    return " | ".join(parts) if parts else None


def _leaf_node(path: OptionPath, record: OptionRecord) -> NixNode:
    if record.redacted:
        key = format_option_path(path)
        text = (
            f"{key} = <redacted>; ({record.comment})"
            if record.comment
            else f"{key} = <redacted>;"
        )
        return CommentNode(text)
    return BindingNode(
        path=path,
        value=record.value,
        comment=_record_comment(record),
        commented=record.commented,
    )


def _emit_trie(
    node: _TrieNode,
    rel_prefix: OptionPath,
    *,
    is_root: bool = False,
) -> list[NixNode]:
    """Recursively converts an option-path trie into folded NixNode entries.

    Folding rules for a node at `rel_prefix`:
    - Pure leaf: emits `rel_prefix = value;` (or a comment if redacted).
    - Single-child branch: collapses the chain into a dotted path (`a.b = value;`).
    - Multi-child non-root branch: wraps children in `rel_prefix = { ... };`.
    - Root node or mixed leaf+children node: emits the leaf (if any) and recurses
      into each child without wrapping `rel_prefix` in an attribute set.
    """
    if node.leaf is not None and not node.children:
        return [_leaf_node(rel_prefix, node.leaf)]

    if node.leaf is None and len(node.children) == 1:
        seg, child = next(iter(node.children.items()))
        return _emit_trie(child, (*rel_prefix, seg))

    if not is_root and node.leaf is None and len(node.children) >= 2:
        folded_children: list[NixNode] = []
        for seg, child in node.children.items():
            folded_children.extend(_emit_trie(child, (seg,)))
        return [
            BindingNode(
                path=rel_prefix,
                value=AttrSetNode(tuple(folded_children)),
            )
        ]

    bindings: list[NixNode] = []
    if node.leaf is not None:
        bindings.append(_leaf_node(rel_prefix, node.leaf))
    for seg, child in node.children.items():
        bindings.extend(_emit_trie(child, (*rel_prefix, seg)))
    return bindings


class NixAttrFolder:
    """Folds flat tuple-path OptionRecords into an idiomatic nested Nix AST.

    Multi-child prefixes fold into nested `{ ... }` attribute sets while
    single-child chains collapse into dotted paths (`wifi.powersave = false;`).
    """

    def fold_records(
        self,
        records: Sequence[OptionRecord],
        *,
        flat: bool = False,
    ) -> tuple[NixNode, ...]:
        """Folds a single group of OptionRecords into NixNode items.

        Example:
            [('networking', 'networkmanager', 'enable'): True,
             ('networking', 'networkmanager', 'wifi', 'powersave'): False]
            -> BindingNode(('networking', 'networkmanager'), AttrSetNode((
                 BindingNode(('enable',), True),
                 BindingNode(('wifi', 'powersave'), False),
               )))
        """
        if not records:
            return ()

        if flat:
            return tuple(_leaf_node(record.path, record) for record in records)

        root = _TrieNode()
        for record in records:
            curr = root
            for seg in record.path:
                curr = curr.children.setdefault(seg, _TrieNode())
            curr.leaf = record

        return tuple(_emit_trie(root, (), is_root=True))

    def fold_configuration(
        self,
        config: SystemConfiguration,
        *,
        flat: bool = False,
        include_source_headers: bool = True,
    ) -> tuple[NixNode, ...]:
        """Folds a SystemConfiguration into ordered Nix AST nodes grouped by source."""
        source_groups = config.by_source()
        if not source_groups:
            return ()

        nodes: list[NixNode] = []
        for idx, (source_id, records) in enumerate(source_groups):
            if idx > 0:
                nodes.append(EmptyLineNode())

            if include_source_headers and source_id is not None:
                name = source_id.split(".")[-1]
                desc = config.sources.get(source_id, "")
                header = f"--- {name}: {desc} ---" if desc else f"--- {name} ---"
                nodes.append(CommentNode(header))

            nodes.extend(self.fold_records(records, flat=flat))

        return tuple(nodes)
