import logging
import tomllib
from typing import Any

logger = logging.getLogger(__name__)


def parse_toml(content: str) -> dict[str, Any]:
    """Parse a TOML document into a dictionary."""
    if not content.strip():
        return {}

    try:
        return tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        logger.warning("Failed to parse TOML config: %s", exc)
        return {}
