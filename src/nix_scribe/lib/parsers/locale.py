def parse_locale_gen(content: str) -> list[tuple[str, str]]:
    """Parse active '<locale> <charset>' entries from /etc/locale.gen."""
    entries: list[tuple[str, str]] = []
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2:
            continue
        entries.append((parts[0], parts[1]))
    return entries
