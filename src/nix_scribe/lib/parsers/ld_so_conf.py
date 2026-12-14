def parse_ld_so_conf(content: str) -> dict[str, list[str]]:
    """Parses ld.so.conf library search path entries."""
    paths = [
        line
        for raw_line in content.splitlines()
        if (line := raw_line.strip()) and not line.startswith("#")
    ]
    return {"paths": paths} if paths else {}
