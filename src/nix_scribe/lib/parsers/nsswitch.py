import re

_ACTION_RE = re.compile(r"\[[^\]]*\]")


def _join_continued_lines(content: str) -> list[str]:
    joined: list[str] = []
    buffer = ""
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            if buffer:
                joined.append(buffer)
                buffer = ""
            continue
        if line.endswith("\\"):
            buffer = f"{buffer} {line[:-1].strip()}".strip()
        else:
            buffer = f"{buffer} {line}".strip()
            joined.append(buffer)
            buffer = ""
    if buffer:
        joined.append(buffer)
    return joined


def parse_nsswitch(content: str) -> dict[str, list[str]]:
    """Parses /etc/nsswitch.conf into a mapping of database name to ordered NSS services."""
    databases: dict[str, list[str]] = {}
    for line in _join_continued_lines(content):
        if ":" not in line:
            continue
        db_raw, spec_raw = line.split(":", 1)
        db = db_raw.strip()
        if not db:
            continue
        cleaned = _ACTION_RE.sub(" ", spec_raw)
        services = cleaned.split()
        databases[db] = services
    return databases
