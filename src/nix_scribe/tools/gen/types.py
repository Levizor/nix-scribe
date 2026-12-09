from __future__ import annotations

from nix_scribe.tools.gen.models import MappedType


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
