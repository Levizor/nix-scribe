import math
import posixpath
import re
import shlex
from typing import Any

XORG_SERVER_BINARIES = frozenset({"X", "Xorg"})
_DPI_RE = re.compile(r"^\s*(\d+)(?:\s*[xX\s]\s*(\d+))?\s*$")
_XSERVERRC_INT_FLAGS = {
    "-dpi": "dpi",
    "-ardelay": "ardelay",
    "-arinterval": "arinterval",
}


def normalize_xorg_identifier(name: str) -> str:
    """Normalizes an xorg.conf keyword or option name per xorg.conf(5) rules."""
    return "".join(ch for ch in name.lower() if ch not in ("_", " ", "\t"))


def parse_xorg_bool(value: str | None) -> bool | None:
    """Parses an xorg.conf(5) boolean value; bare options (None) default to True."""
    if value is None:
        return True
    normalized = value.strip().lower()
    if normalized in ("1", "on", "true", "yes"):
        return True
    if normalized in ("0", "off", "false", "no"):
        return False
    return None


def parse_xorg_int(value: str | None) -> int | None:
    """Parses an integer value from an xorg.conf directive or Xorg CLI flag."""
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def parse_xorg_number(value: str | None) -> int | float | None:
    """Parses a finite numeric value from an xorg.conf option."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        pass
    try:
        parsed = float(cleaned)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def parse_xorg_number_list(value: str | None) -> list[int | float] | None:
    """Parses a whitespace-separated list of finite numbers from an xorg.conf option."""
    if value is None:
        return None
    tokens = value.split()
    if not tokens:
        return None
    numbers: list[int | float] = []
    for token in tokens:
        parsed = parse_xorg_number(token)
        if parsed is None:
            return None
        numbers.append(parsed)
    return numbers


def parse_xorg_dpi(value: str | None) -> tuple[int, int] | None:
    """Parses an xorg.conf DPI string ('96 x 96' or '96') into an (x, y) pair."""
    if value is None:
        return None
    match = _DPI_RE.match(value)
    if not match:
        return None
    x_dpi = int(match.group(1))
    y_dpi = int(match.group(2)) if match.group(2) is not None else x_dpi
    return (x_dpi, y_dpi)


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


def _extract_xserverrc_flags(args: list[str]) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    idx = 0
    while idx < len(args):
        token = args[idx]
        if idx + 1 < len(args):
            if token in _XSERVERRC_INT_FLAGS:
                parsed = parse_xorg_int(args[idx + 1])
                if parsed is not None and parsed > 0:
                    flags[_XSERVERRC_INT_FLAGS[token]] = parsed
                idx += 2
                continue
            if token in ("-listen", "-nolisten"):
                if args[idx + 1].lower() == "tcp":
                    flags["listen_tcp"] = token == "-listen"
                idx += 2
                continue
        idx += 1
    return flags


def parse_xserverrc(content: str) -> dict[str, Any]:
    """Extracts X/Xorg arguments and known CLI flags from an xserverrc script."""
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

        idx = 1 if tokens[0] == "exec" else 0
        if idx >= len(tokens):
            continue

        if posixpath.basename(tokens[idx]) in XORG_SERVER_BINARIES:
            args.extend(
                token for token in tokens[idx + 1 :] if token not in ("$@", "$*")
            )

    return {"args": args, **_extract_xserverrc_flags(args)}
