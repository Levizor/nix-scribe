import tomllib
from typing import Any


def parse_toml(content: str) -> dict[str, Any]:
    """Parse a TOML document into a dictionary.

    Raises on malformed TOML so ``ConfigReader`` logs the failing file path.
    """
    if not content.strip():
        return {}

    return tomllib.loads(content)
