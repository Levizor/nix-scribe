from typing import Any

from nix_scribe.lib.parsers.text import iter_active_lines


def parse_pam(content: str) -> dict[str, Any]:
    """Parses a PAM service configuration file into structured rules and raw lines."""
    rules: list[dict[str, Any]] = []
    raw_lines: list[str] = []

    for line in iter_active_lines(content):
        raw_lines.append(line)
        parts = line.split()
        if len(parts) >= 3:
            rules.append(
                {
                    "type": parts[0],
                    "control": parts[1],
                    "module": parts[2],
                    "args": parts[3:],
                    "raw": line,
                }
            )

    return {"rules": rules, "raw_lines": raw_lines}
