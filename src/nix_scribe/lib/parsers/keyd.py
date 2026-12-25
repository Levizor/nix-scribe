"""Parser for keyd INI-like keyboard configuration files."""

from typing import Any

from nix_scribe.lib.parsers.ini import parse_ini


def parse_keyd(content: str) -> dict[str, Any]:
    """Parse a keyd ``.conf`` file into structured sections.

    Splits ``[ids]`` (bare device identifiers without ``=``, often containing
    ``:``), compound layer sections (containing ``+``), and standard INI
    sections parsed via ``parse_ini``. Returns a dict with keys ``ids``
    (``list[str]``), ``sections`` (``dict[str, dict[str, str]]``), and
    ``compound_raw`` (``str``).
    """
    ids: list[str] = []
    ini_lines: list[str] = []
    compound_blocks: list[str] = []

    current_section: str | None = None
    current_compound: list[str] = []

    def _flush_compound() -> None:
        if current_compound:
            while current_compound and not current_compound[-1].strip():
                current_compound.pop()
            if current_compound:
                compound_blocks.append("\n".join(current_compound))
            current_compound.clear()

    for raw_line in content.splitlines():
        stripped = raw_line.strip()

        if stripped.startswith("[") and stripped.endswith("]") and len(stripped) > 2:
            _flush_compound()
            section_name = stripped[1:-1].strip()
            current_section = section_name

            if section_name == "ids":
                continue
            if "+" in section_name:
                current_compound.append(raw_line)
            else:
                ini_lines.append(raw_line)
            continue

        if current_section == "ids":
            if stripped and not stripped.startswith("#"):
                ids.append(stripped)
        elif current_section is not None and "+" in current_section:
            if stripped or current_compound:
                current_compound.append(raw_line)
        elif current_section is not None:
            ini_lines.append(raw_line)

    _flush_compound()

    sections: dict[str, dict[str, str]] = {}
    if ini_lines:
        sections = parse_ini(
            "\n".join(ini_lines),
            preserve_case=True,
            delimiters=("=",),
            comment_prefixes=("#",),
        )
        # Drop empty sections that only contained comments or blank lines.
        sections = {name: entries for name, entries in sections.items() if entries}

    return {
        "ids": ids,
        "sections": sections,
        "compound_raw": "\n\n".join(compound_blocks),
    }
