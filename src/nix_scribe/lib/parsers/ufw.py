import shlex
from typing import Any

from nix_scribe.lib.parsers.scalars import parse_port_range
from nix_scribe.lib.parsers.text import iter_active_lines

_IGNORED_VALUE_FLAGS = frozenset(
    {
        "--comment",
        "--log-prefix",
        "--log-level",
        "--reject-with",
        "--ctstate",
        "--state",
        "--limit",
        "--limit-burst",
        "--dst-type",
        "--src-type",
        "--rt-type",
        "--hl-eq",
        "--seconds",
        "--hitcount",
        "--name",
    }
)

# Maps iptables flags to (rule_field, lowercase_value).
_SCALAR_FLAG_MAP: dict[str, tuple[str, bool]] = {
    "-j": ("target", False),
    "--jump": ("target", False),
    "-p": ("protocol", True),
    "--protocol": ("protocol", True),
    "-i": ("in_interface", False),
    "--in-interface": ("in_interface", False),
    "-o": ("out_interface", False),
    "--out-interface": ("out_interface", False),
    "-s": ("source", False),
    "--source": ("source", False),
    "--src": ("source", False),
    "-d": ("destination", False),
    "--destination": ("destination", False),
    "--dst": ("destination", False),
    "--icmp-type": ("icmp_type", True),
    "--icmpv6-type": ("icmp_type", True),
}

_PORT_LIST_FLAG_MAP: dict[str, str] = {
    "--dport": "dports",
    "--destination-port": "dports",
    "--dports": "dports",
    "--destination-ports": "dports",
    "--sport": "sports",
    "--source-port": "sports",
    "--sports": "sports",
    "--source-ports": "sports",
}


def _parse_port_list(raw: str) -> list[tuple[int, int]]:
    ports: list[tuple[int, int]] = []
    for part in raw.split(","):
        parsed = parse_port_range(part.strip(), sep=":")
        if parsed is not None:
            ports.append(parsed)
    return ports


def _parse_rule_line(line: str, table: str) -> dict[str, Any] | None:
    try:
        tokens = shlex.split(line)
    except ValueError:
        return None

    if len(tokens) < 2 or tokens[0] not in ("-A", "--append"):
        return None

    rule: dict[str, Any] = {
        "table": table,
        "chain": tokens[1],
        "target": None,
        "protocol": None,
        "in_interface": None,
        "out_interface": None,
        "source": None,
        "destination": None,
        "dports": [],
        "sports": [],
        "icmp_type": None,
        "modules": [],
        "negated": False,
    }

    i = 2
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "!":
            rule["negated"] = True
            i += 1
            continue

        has_next = i + 1 < n
        if has_next and tok in _SCALAR_FLAG_MAP:
            field, lowercase = _SCALAR_FLAG_MAP[tok]
            val = tokens[i + 1]
            rule[field] = val.lower() if lowercase else val
            i += 2
        elif has_next and tok in _PORT_LIST_FLAG_MAP:
            rule[_PORT_LIST_FLAG_MAP[tok]].extend(_parse_port_list(tokens[i + 1]))
            i += 2
        elif has_next and tok in ("-m", "--match"):
            rule["modules"].append(tokens[i + 1].lower())
            i += 2
        elif has_next and tok in _IGNORED_VALUE_FLAGS:
            i += 2
        else:
            i += 1

    return rule


def parse_ufw_rules(content: str) -> dict[str, Any]:
    """Parses a UFW iptables-restore format rules file into structured rule entries."""
    rules: list[dict[str, Any]] = []
    current_table = "filter"

    for line in iter_active_lines(content, comment_prefixes=("#", ":")):
        if line == "COMMIT":
            current_table = "filter"
            continue
        if line.startswith("*"):
            table_name = line[1:].strip()
            if table_name:
                current_table = table_name
            continue

        rule = _parse_rule_line(line, current_table)
        if rule is not None:
            rules.append(rule)

    return {"rules": rules}
