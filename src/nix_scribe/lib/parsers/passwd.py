"""Parsers for POSIX ``/etc/passwd``, ``/etc/shadow``, and ``/etc/sub{uid,gid}`` files."""

from dataclasses import dataclass

from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.parsers.text import iter_active_lines


@dataclass(frozen=True, slots=True)
class PasswdEntry:
    name: str
    uid: int
    gid: int
    gecos: str
    home: str
    shell: str


@dataclass(frozen=True, slots=True)
class ShadowEntry:
    name: str
    password: str
    expires: str | None


@dataclass(frozen=True, slots=True)
class SubIdEntry:
    name: str
    start: int
    count: int


def parse_passwd(content: str) -> list[PasswdEntry]:
    """Parses colon-delimited ``/etc/passwd`` records, skipping invalid lines."""
    entries: list[PasswdEntry] = []
    for line in iter_active_lines(content):
        parts = line.split(":")
        if len(parts) < 7 or not parts[0]:
            continue
        uid = parse_int(parts[2], minimum=0)
        gid = parse_int(parts[3], minimum=0)
        if uid is None or gid is None:
            continue
        entries.append(
            PasswdEntry(
                name=parts[0],
                uid=uid,
                gid=gid,
                gecos=parts[4],
                home=parts[5],
                shell=parts[6],
            )
        )
    return entries


def parse_shadow(content: str) -> dict[str, ShadowEntry]:
    """Parses ``/etc/shadow`` records keyed by username."""
    entries: dict[str, ShadowEntry] = {}
    for line in iter_active_lines(content):
        parts = line.split(":")
        if len(parts) < 2 or not parts[0]:
            continue
        expires = parts[7] if len(parts) > 7 and parts[7] else None
        entries[parts[0]] = ShadowEntry(
            name=parts[0], password=parts[1], expires=expires
        )
    return entries


def parse_subid(content: str) -> list[SubIdEntry]:
    """Parses subordinate ID ranges from ``/etc/subuid`` or ``/etc/subgid``."""
    entries: list[SubIdEntry] = []
    for line in iter_active_lines(content):
        parts = line.split(":")
        if len(parts) != 3 or not parts[0]:
            continue
        start = parse_int(parts[1], minimum=0)
        count = parse_int(parts[2], minimum=0)
        if start is None or count is None:
            continue
        entries.append(SubIdEntry(name=parts[0], start=start, count=count))
    return entries
