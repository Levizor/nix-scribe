"""Format-pure parser for Vixie cron / cronie system crontab files."""

import re
from typing import Any

_ENV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_SPECIAL_SCHEDULE_RE = re.compile(
    r"^@(?:reboot|yearly|annually|monthly|weekly|daily|midnight|hourly)\s+\S+\s+\S+",
    re.IGNORECASE,
)


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _is_job_line(line: str) -> bool:
    if _SPECIAL_SCHEDULE_RE.match(line):
        return True
    # System crontab entries have five schedule fields, a user field, and a command.
    return len(line.split(None, 6)) >= 7


def parse_crontab(content: str) -> dict[str, Any]:
    """Parse system crontab content into environment variables and job lines."""
    env: dict[str, str] = {}
    jobs: list[str] = []

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        env_match = _ENV_RE.match(line)
        if env_match:
            key, value = env_match.groups()
            env[key] = _strip_quotes(value.strip())
            continue

        if _is_job_line(line):
            jobs.append(line)

    return {"env": env, "jobs": jobs}
