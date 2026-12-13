from typing import Any


def parse_tmpfiles(content: str) -> dict[str, Any]:
    """Parses systemd tmpfiles.d configuration into a list of rule records."""
    rules: list[dict[str, str | None]] = []

    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        fields = stripped.split(None, 6)
        if len(fields) < 2:
            continue

        rules.append(
            {
                "type": fields[0],
                "path": fields[1],
                "mode": fields[2] if len(fields) > 2 else None,
                "user": fields[3] if len(fields) > 3 else None,
                "group": fields[4] if len(fields) > 4 else None,
                "age": fields[5] if len(fields) > 5 else None,
                "argument": fields[6] if len(fields) > 6 else None,
            }
        )

    return {"rules": rules}
