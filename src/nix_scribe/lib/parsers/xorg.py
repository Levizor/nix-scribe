import os
import shlex
from typing import Any

XORG_SERVER_BINARIES = frozenset({"X", "Xorg"})


def normalize_xorg_identifier(name: str) -> str:
    """Normalizes an xorg.conf keyword or option name per xorg.conf(5) rules."""
    return "".join(ch for ch in name.lower() if ch not in ("_", " ", "\t"))


def _strip_xorg_comment(line: str) -> str:
    in_quotes = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_quotes:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_quotes = False
        else:
            if ch == '"':
                in_quotes = True
            elif ch == "#":
                return line[:idx].strip()
    return line.strip()


def _tokenize_xorg_line(line: str) -> list[str]:
    tokens: list[str] = []
    buf: list[str] = []
    in_quotes = False
    in_token = False
    escaped = False

    for ch in line:
        if escaped:
            buf.append(ch)
            escaped = False
            continue

        if in_quotes:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_quotes = False
                tokens.append("".join(buf))
                buf = []
                in_token = False
            else:
                buf.append(ch)
            continue

        if ch == "#":
            break
        if ch == '"':
            if in_token:
                tokens.append("".join(buf))
                buf = []
                in_token = False
            in_quotes = True
        elif ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf = []
                in_token = False
        else:
            buf.append(ch)
            in_token = True

    if in_token or in_quotes:
        tokens.append("".join(buf))

    return tokens


def parse_xorg_conf(content: str) -> dict[str, Any]:
    """Parses xorg.conf(5) text into structured Section and SubSection records."""
    sections: list[dict[str, Any]] = []
    stack: list[dict[str, Any]] = []

    for line in content.splitlines():
        raw = _strip_xorg_comment(line)
        if not raw:
            continue

        tokens = _tokenize_xorg_line(raw)
        if not tokens:
            continue

        keyword_norm = normalize_xorg_identifier(tokens[0])

        if keyword_norm == "section" and len(tokens) >= 2 and not stack:
            section: dict[str, Any] = {
                "type": tokens[1],
                "entries": [],
                "options": [],
                "subsections": [],
                "raw_lines": [],
            }
            sections.append(section)
            stack.append(section)
            continue

        if keyword_norm == "endsection":
            if stack:
                stack.clear()
            continue

        if not stack:
            continue

        if keyword_norm == "subsection" and len(tokens) >= 2 and len(stack) == 1:
            subsection: dict[str, Any] = {
                "type": tokens[1],
                "entries": [],
                "options": [],
                "raw_lines": [],
            }
            stack[0]["subsections"].append(subsection)
            stack[0]["raw_lines"].append(raw)
            stack.append(subsection)
            continue

        if keyword_norm == "endsubsection" and len(stack) > 1:
            stack[0]["raw_lines"].append(raw)
            stack.pop()
            continue

        current = stack[-1]
        current["raw_lines"].append(raw)
        if len(stack) > 1:
            stack[0]["raw_lines"].append(f"  {raw}")

        if keyword_norm == "option" and len(tokens) >= 2:
            current["options"].append(
                {
                    "name": tokens[1],
                    "value": tokens[2] if len(tokens) >= 3 else None,
                    "raw": raw,
                }
            )
        else:
            current["entries"].append(
                {
                    "keyword": tokens[0],
                    "args": tokens[1:],
                    "raw": raw,
                }
            )

    return {"sections": sections}


def parse_xserverrc(content: str) -> dict[str, Any]:
    """Extracts X/Xorg command-line arguments from an xserverrc shell script."""
    args: list[str] = []

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        try:
            tokens = shlex.split(stripped, comments=True)
        except ValueError:
            tokens = stripped.split()

        if not tokens:
            continue

        idx = 0
        if tokens[0] == "exec":
            idx = 1

        if idx >= len(tokens):
            continue

        executable = os.path.basename(tokens[idx])
        if executable in XORG_SERVER_BINARIES:
            for token in tokens[idx + 1 :]:
                if token in ("$@", "$*"):
                    continue
                args.append(token)

    return {"args": args}
