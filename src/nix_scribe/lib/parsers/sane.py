def parse_sane_net_conf(content: str) -> dict[str, list[str]]:
    """Parses active entries from /etc/sane.d/net.conf."""
    entries = [
        line
        for raw_line in content.splitlines()
        if (line := raw_line.strip()) and not line.startswith("#")
    ]
    return {"lines": entries} if entries else {}
