import re
from dataclasses import dataclass

_INCLUDE_DIRECTIVE_RE = re.compile(r"^@include(?:dir)?\b")
_NON_RULE_PREFIX_RE = re.compile(
    r"^(?:Defaults\b|Defaults[:@!>]|(?:User|Runas|Host|Cmnd)_Alias\b|@include(?:dir)?\b)"
)
_SUDOERS_RULE_RE = re.compile(
    r"^(?P<principal>\S+)\s+"
    r"(?P<host>\S+?)\s*=\s*"
    r"(?:\(\s*(?P<runas>[^)]*?)\s*\)\s*)?"
    r"(?P<tags>(?:[A-Za-z_]+\s*:\s*)*)"
    r"(?P<command>.+?)\s*$"
)


@dataclass(frozen=True)
class SudoersRule:
    """Structured representation of a single sudoers user specification rule."""

    principal: str
    host: str
    runas: str | None
    tags: tuple[str, ...]
    command: str


def parse_sudoers_rule(line: str) -> SudoersRule | None:
    """Parse a single sudoers rule line into its components, or None if not a rule."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or _NON_RULE_PREFIX_RE.match(stripped):
        return None

    match = _SUDOERS_RULE_RE.match(stripped)
    if not match:
        return None

    tags_raw = match.group("tags")
    tags = tuple(tag.strip().upper() for tag in tags_raw.split(":") if tag.strip())
    runas = match.group("runas")

    return SudoersRule(
        principal=match.group("principal"),
        host=match.group("host"),
        runas=runas.strip() if runas is not None else None,
        tags=tags,
        command=match.group("command").strip(),
    )


def parse_sudoers(content: str) -> dict[str, list[str]]:
    """
    Parses a sudoers configuration file content into lists of defaults, rules, includes, and raw lines.
    """
    defaults: list[str] = []
    rules: list[str] = []
    includes: list[str] = []
    raw_lines: list[str] = []

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        raw_lines.append(stripped)

        if stripped.startswith("Defaults"):
            defaults.append(stripped)
        elif _INCLUDE_DIRECTIVE_RE.match(stripped):
            includes.append(stripped)
        else:
            rules.append(stripped)

    return {
        "defaults": defaults,
        "rules": rules,
        "includes": includes,
        "raw_lines": raw_lines,
    }
