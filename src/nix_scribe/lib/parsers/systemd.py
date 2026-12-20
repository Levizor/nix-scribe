"""Pure parser for systemd unit files and drop-ins following ``systemd.syntax(7)``."""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SystemdUnit:
    """Parsed representation of one or more merged systemd unit files."""

    sections: dict[str, dict[str, list[str]]] = field(default_factory=dict)

    def get(self, section: str, key: str, default: str | None = None) -> str | None:
        """Return the last assigned value for ``(section, key)``, or ``default``."""
        values = self.sections.get(section, {}).get(key)
        if not values:
            return default
        return values[-1]

    def get_all(self, section: str, key: str) -> list[str]:
        """Return a copy of all accumulated values for ``(section, key)``."""
        values = self.sections.get(section, {}).get(key)
        return list(values) if values else []

    def has_key(self, section: str, key: str) -> bool:
        """Return True if ``key`` appeared in ``section``, even if cleared via ``Key=``."""
        return key in self.sections.get(section, {})

    def section(self, name: str) -> dict[str, list[str]]:
        """Return the key-to-values mapping for ``name``, or an empty dict."""
        return self.sections.get(name, {})

    def __bool__(self) -> bool:
        return bool(self.sections)


def unescape_systemd_value(value: str) -> str:
    """Unescape doubled percent signs (``%%`` -> ``%``) while leaving specifiers intact."""
    return value.replace("%%", "%")


def _iter_logical_lines(content: str) -> Iterator[str]:
    buffer: list[str] = []
    for raw_line in content.splitlines():
        if raw_line.lstrip().startswith(("#", ";")):
            continue
        if raw_line.endswith("\\"):
            # systemd replaces a trailing continuation backslash with a single space.
            buffer.append(raw_line[:-1] + " ")
            continue
        if buffer:
            buffer.append(raw_line)
            yield "".join(buffer)
            buffer.clear()
        else:
            yield raw_line

    if buffer:
        yield "".join(buffer)


def parse_systemd_entries(content: str) -> list[tuple[str, str, str]]:
    """Parse systemd unit content into ordered ``(section, key, value)`` entries."""
    entries: list[tuple[str, str, str]] = []
    current_section: str | None = None

    for line in _iter_logical_lines(content):
        stripped = line.strip()
        if not stripped:
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            current_section = stripped[1:-1] or None
            continue

        if current_section is None or "=" not in stripped:
            continue

        raw_key, raw_value = stripped.split("=", 1)
        key = raw_key.strip()
        if not key:
            continue

        value = unescape_systemd_value(raw_value.strip())
        entries.append((current_section, key, value))

    return entries


def apply_systemd_entries(
    sections: dict[str, dict[str, list[str]]],
    entries: Sequence[tuple[str, str, str]],
) -> None:
    """Merge ``(section, key, value)`` entries into ``sections`` with empty-value resets."""
    for section, key, value in entries:
        sec = sections.setdefault(section, {})
        if value == "":
            sec[key] = []
        else:
            sec.setdefault(key, []).append(value)


def parse_systemd_unit(content: str) -> SystemdUnit:
    """Parse a single systemd unit file or drop-in string."""
    sections: dict[str, dict[str, list[str]]] = {}
    apply_systemd_entries(sections, parse_systemd_entries(content))
    return SystemdUnit(sections)


def parse_systemd_unit_files(contents: Iterable[str]) -> SystemdUnit:
    """Parse and merge multiple systemd unit/drop-in contents in order."""
    sections: dict[str, dict[str, list[str]]] = {}
    for content in contents:
        apply_systemd_entries(sections, parse_systemd_entries(content))
    return SystemdUnit(sections)
