import shlex
from typing import Any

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


def _parse_rule_line(line: str, table: str) -> dict[str, Any] | None:
    try:
        tokens = shlex.split(line)
    except ValueError:
        return None

    if len(tokens) < 2 or tokens[0] not in ("-A", "--append"):
        return None

    chain = tokens[1]
    target: str | None = None
    protocol: str | None = None
    in_interface: str | None = None
    out_interface: str | None = None
    source: str | None = None
    destination: str | None = None
    dports: list[str] = []
    sports: list[str] = []
    icmp_type: str | None = None
    modules: list[str] = []
    negated = False

    i = 2
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "!":
            negated = True
            i += 1
            continue

        has_next = i + 1 < n
        if tok in ("-j", "--jump") and has_next:
            target = tokens[i + 1]
            i += 2
        elif tok in ("-p", "--protocol") and has_next:
            protocol = tokens[i + 1].lower()
            i += 2
        elif tok in ("-i", "--in-interface") and has_next:
            in_interface = tokens[i + 1]
            i += 2
        elif tok in ("-o", "--out-interface") and has_next:
            out_interface = tokens[i + 1]
            i += 2
        elif tok in ("-s", "--source", "--src") and has_next:
            source = tokens[i + 1]
            i += 2
        elif tok in ("-d", "--destination", "--dst") and has_next:
            destination = tokens[i + 1]
            i += 2
        elif tok in ("--dport", "--destination-port") and has_next:
            dports.append(tokens[i + 1])
            i += 2
        elif tok in ("--dports", "--destination-ports") and has_next:
            dports.extend(p.strip() for p in tokens[i + 1].split(",") if p.strip())
            i += 2
        elif tok in ("--sport", "--source-port") and has_next:
            sports.append(tokens[i + 1])
            i += 2
        elif tok in ("--sports", "--source-ports") and has_next:
            sports.extend(p.strip() for p in tokens[i + 1].split(",") if p.strip())
            i += 2
        elif tok in ("--icmp-type", "--icmpv6-type") and has_next:
            icmp_type = tokens[i + 1].lower()
            i += 2
        elif tok in ("-m", "--match") and has_next:
            modules.append(tokens[i + 1].lower())
            i += 2
        elif tok in _IGNORED_VALUE_FLAGS and has_next:
            i += 2
        else:
            i += 1

    return {
        "table": table,
        "chain": chain,
        "target": target,
        "protocol": protocol,
        "in_interface": in_interface,
        "out_interface": out_interface,
        "source": source,
        "destination": destination,
        "dports": dports,
        "sports": sports,
        "icmp_type": icmp_type,
        "modules": modules,
        "negated": negated,
    }


def parse_ufw_rules(content: str) -> dict[str, Any]:
    """Parses a UFW iptables-restore format rules file into structured rule entries."""
    rules: list[dict[str, Any]] = []
    current_table = "filter"

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(":"):
            continue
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
