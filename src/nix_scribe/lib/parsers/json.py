import json
from typing import Any


def parse_json(content: str) -> dict[str, Any]:
    """Parse a JSON object document into a dictionary.

    Raises on malformed JSON or non-object roots so ``ConfigReader`` logs the file path.
    """
    if not content.strip():
        return {}

    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected top-level JSON object, got {type(parsed).__name__}")
    return parsed
