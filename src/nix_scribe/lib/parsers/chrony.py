from typing import Any

COMMENT_PREFIXES = ("#", "%", "!", ";")
SOURCE_DIRECTIVES = frozenset({"server", "pool", "peer"})


def parse_chrony_config(content: str) -> dict[str, Any]:
    """Parses chrony.conf text into a list of directive records."""
    directives: list[dict[str, Any]] = []

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(COMMENT_PREFIXES):
            continue

        tokens = stripped.split()
        directives.append(
            {
                "name": tokens[0].lower(),
                "args": tokens[1:],
                "raw": stripped,
            }
        )

    return {"directives": directives}


def parse_chrony_sources(content: str) -> dict[str, Any]:
    """Parses a chrony .sources file, retaining only NTP source directives."""
    parsed = parse_chrony_config(content)
    return {
        "directives": [
            d for d in parsed["directives"] if d["name"] in SOURCE_DIRECTIVES
        ]
    }
