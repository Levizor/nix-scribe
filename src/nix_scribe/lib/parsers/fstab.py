from typing import Any

FSTAB_ESCAPES = (
    ("\\040", " "),
    ("\\011", "\t"),
    ("\\012", "\n"),
    ("\\134", "\\"),
)


def _unescape_fstab_field(value: str) -> str:
    for escaped, replacement in FSTAB_ESCAPES:
        value = value.replace(escaped, replacement)
    return value


def parse_mount_options(options: str | list[str]) -> dict[str, str | None]:
    """Parses comma-separated mount options into a key-to-value mapping."""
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


def parse_fstab(content: str) -> dict[str, Any]:
    """Parses /etc/fstab content into a list of mount entry records."""
    entries: list[dict[str, Any]] = []

    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        fields = stripped.split()
        if len(fields) < 4:
            continue

        fs_spec = _unescape_fstab_field(fields[0])
        mount_point = _unescape_fstab_field(fields[1])
        fs_type = fields[2]
        options = [opt for opt in fields[3].split(",") if opt]

        dump = 0
        if len(fields) >= 5:
            try:
                dump = int(fields[4])
            except ValueError:
                dump = 0

        passno = 0
        if len(fields) >= 6:
            try:
                passno = int(fields[5])
            except ValueError:
                passno = 0

        entries.append(
            {
                "fs_spec": fs_spec,
                "mount_point": mount_point,
                "fs_type": fs_type,
                "options": options,
                "dump": dump,
                "passno": passno,
            }
        )

    return {"entries": entries}
