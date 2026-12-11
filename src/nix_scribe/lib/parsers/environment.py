import re

VALID_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
EXPORT_PREFIX = re.compile(r"^export[ \t]+")


def _has_line_continuation(line: str) -> bool:
    trailing_backslashes = len(line) - len(line.rstrip("\\"))
    return trailing_backslashes % 2 == 1


def _join_continued_lines(content: str) -> list[str]:
    joined: list[str] = []
    pending = ""

    for raw_line in content.splitlines():
        if pending:
            line = pending + raw_line
            pending = ""
        else:
            stripped = raw_line.lstrip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            line = raw_line

        if _has_line_continuation(line):
            pending = line[:-1]
        else:
            joined.append(line)

    if pending:
        joined.append(pending)

    return joined


def _unquote_value(value: str) -> str:
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1]

    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        inner = value[1:-1]
        out: list[str] = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\" and i + 1 < len(inner) and inner[i + 1] in ('"', "\\"):
                out.append(inner[i + 1])
                i += 2
            else:
                out.append(ch)
                i += 1
        return "".join(out)

    return value


def parse_environment(content: str) -> dict[str, str]:
    """Parses /etc/environment and systemd environment.d(5) files into string key-value pairs."""
    result: dict[str, str] = {}

    for raw_line in _join_continued_lines(content):
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue

        line = EXPORT_PREFIX.sub("", line, count=1)
        if "=" not in line:
            continue

        raw_key, raw_value = line.split("=", 1)
        key = raw_key.strip()
        if not VALID_ENV_NAME.match(key):
            continue

        result[key] = _unquote_value(raw_value.strip())

    return result
