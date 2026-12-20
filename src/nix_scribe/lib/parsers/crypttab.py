from typing import Any


def parse_crypttab_options(options: str | list[str]) -> dict[str, str | None]:
    """Parse comma-separated crypttab(5) options into a key-to-value mapping."""
    items = options.split(",") if isinstance(options, str) else options
    parsed: dict[str, str | None] = {}
    for raw_item in items:
        item = raw_item.strip()
        if not item:
            continue
        if "=" in item:
            key, val = item.split("=", 1)
            parsed[key.strip()] = val.strip()
        else:
            parsed[item] = None
    return parsed


def parse_crypttab(content: str) -> dict[str, Any]:
    """Parse crypttab(5) content into a list of encrypted device records."""
    entries: list[dict[str, Any]] = []

    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        fields = stripped.split()
        if len(fields) < 2:
            continue

        name = fields[0]
        device = fields[1]
        raw_key = fields[2] if len(fields) >= 3 else None
        key_file = None if raw_key in (None, "none", "-") else raw_key
        options = (
            [opt.strip() for opt in fields[3].split(",") if opt.strip()]
            if len(fields) >= 4
            else []
        )

        entries.append(
            {
                "name": name,
                "device": device,
                "key_file": key_file,
                "options": options,
            }
        )

    return {"entries": entries}
