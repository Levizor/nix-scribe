_SWAP_SEP = str.maketrans("./", "/.")


def _normalize_sysctl_key(key: str) -> str:
    """Normalizes a sysctl.d(5) key to dot-separated form.

    If the first separator is '/', dots and slashes are interchanged so keys like
    'net/ipv4/ip_forward' and 'net/ipv4/conf/enp3s0.200/forwarding' map to their
    equivalent dot-first forms.
    """
    dot_idx = key.find(".")
    slash_idx = key.find("/")
    if slash_idx != -1 and (dot_idx == -1 or slash_idx < dot_idx):
        return key.translate(_SWAP_SEP)
    return key


def parse_sysctl(content: str) -> dict[str, str]:
    """Parses sysctl.conf(5) and sysctl.d(5) configuration content."""
    result: dict[str, str] = {}

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue
        if "=" not in stripped:
            continue

        raw_key, raw_value = stripped.split("=", 1)
        key = raw_key.strip()
        if key.startswith("-"):
            key = key[1:].strip()
        if not key:
            continue

        result[_normalize_sysctl_key(key)] = raw_value.strip()

    return result
