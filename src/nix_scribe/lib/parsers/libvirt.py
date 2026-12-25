"""Parser for QEMU `/etc/qemu/bridge.conf`."""


def parse_qemu_bridge_conf(content: str) -> dict[str, list[str]]:
    """Parses `/etc/qemu/bridge.conf` directives (`allow`, `deny`, `include`)."""
    result: dict[str, list[str]] = {}
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        directive = parts[0].strip().lower()
        value = parts[1].strip()
        if directive in ("allow", "deny", "include") and value:
            result.setdefault(directive, []).append(value)
    return result
