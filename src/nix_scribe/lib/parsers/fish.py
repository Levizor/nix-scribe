"""Format-pure parser for Fish shell configuration directives.

Extracts top-level `alias` and unconditional `abbr` definitions from fish
script files while skipping comments, functions, conditionals, and raw shell
boilerplate.
"""

import shlex

_BLOCK_OPENERS = frozenset({"if", "for", "while", "switch", "begin", "function"})
_ALIAS_SKIP_FLAGS = frozenset({"-s", "--save"})
_ABBR_ADD_FLAGS = frozenset({"-a", "--add", "-g", "--global", "-U", "--universal"})


def _parse_alias(tokens: list[str]) -> tuple[str, str] | None:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in _ALIAS_SKIP_FLAGS:
            idx += 1
            continue
        if tok.startswith("-"):
            return None
        break

    args = tokens[idx:]
    if not args:
        return None

    first = args[0]
    if "=" in first:
        name, first_val = first.split("=", 1)
        parts = [first_val, *args[1:]] if first_val else args[1:]
        value = " ".join(parts)
    else:
        if len(args) < 2:
            return None
        name = first
        value = " ".join(args[1:])

    if not name or not value or name.startswith("-"):
        return None
    return name, value


def _parse_abbr(tokens: list[str]) -> tuple[str, str] | None:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in _ABBR_ADD_FLAGS:
            idx += 1
            continue
        if tok.startswith("-"):
            # Skip query/erase/regex/function/position/command/set-cursor abbrs
            # that cannot be represented as plain name -> expansion strings.
            return None
        break

    args = tokens[idx:]
    if len(args) < 2:
        return None

    name = args[0]
    expansion = " ".join(args[1:])
    if not name or not expansion or name.startswith("-") or "=" in name:
        return None
    return name, expansion


def _split_tokens(line: str) -> list[str] | None:
    try:
        tokens = shlex.split(line, comments=True, posix=True)
    except ValueError:
        return None
    return tokens or None


def _update_block_depth(tokens: list[str], depth: int) -> int:
    stmt_start = True
    for tok in tokens:
        ends_stmt = tok.endswith(";")
        word = tok.rstrip(";")
        if stmt_start:
            if word in _BLOCK_OPENERS:
                depth += 1
            elif word == "end":
                depth = max(0, depth - 1)
        stmt_start = ends_stmt
    return depth


def parse_fish_config(content: str) -> dict[str, dict[str, str]]:
    """Parse top-level `alias` and `abbr` directives from a fish script.

    Returns `{"aliases": {name: value}, "abbrs": {name: expansion}}`.
    Directives nested inside `function`, `if`, `for`, `while`, `switch`, or
    `begin` blocks are ignored.
    """
    aliases: dict[str, str] = {}
    abbrs: dict[str, str] = {}
    depth = 0

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        tokens = _split_tokens(line)
        if not tokens:
            continue

        if depth > 0:
            depth = _update_block_depth(tokens, depth)
            continue

        head = tokens[0]
        if head in _BLOCK_OPENERS:
            depth = _update_block_depth(tokens, depth)
            continue
        if head == "end":
            continue

        if head == "alias":
            parsed = _parse_alias(tokens[1:])
            if parsed is not None:
                aliases[parsed[0]] = parsed[1]
        elif head == "abbr":
            parsed = _parse_abbr(tokens[1:])
            if parsed is not None:
                abbrs[parsed[0]] = parsed[1]

    return {"aliases": aliases, "abbrs": abbrs}
