import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


def parse_json(content: str) -> dict[str, Any]:
    """Parse a JSON object document into a dictionary."""
    if not content.strip():
        return {}

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse JSON config: %s", exc)
        return {}

    if not isinstance(parsed, dict):
        logger.warning("Expected top-level JSON object, got %s", type(parsed).__name__)
        return {}

    return parsed
