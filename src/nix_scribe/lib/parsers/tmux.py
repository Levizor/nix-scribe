"""Format-pure parser for tmux configuration files (/etc/tmux.conf)."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

_NEGATIVE_INT_RE = re.compile(r"^-\d+$")


@dataclass(frozen=True)
class TmuxDirective:
    """A single non-comment directive parsed from a tmux configuration file."""

    command: str
    flags: tuple[str, ...]
    args: tuple[str, ...]
    raw: str
    compound: bool = False


def parse_tmux_conf(text: str) -> list[TmuxDirective]:
    """Parse tmux.conf text into ordered directives, skipping blanks and comments."""
    directives: list[TmuxDirective] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        try:
            tokens = shlex.split(stripped, comments=False)
        except ValueError:
            directives.append(
                TmuxDirective(
                    command="", flags=(), args=(), raw=stripped, compound=True
                )
            )
            continue

        if not tokens:
            continue

        # Treat chained commands (`cmd1 \; cmd2` or trailing `;`) as opaque so
        # callers preserve the full line instead of dropping trailing commands.
        if any(token == ";" or token.endswith(";") for token in tokens):
            directives.append(
                TmuxDirective(
                    command=tokens[0],
                    flags=(),
                    args=(),
                    raw=stripped,
                    compound=True,
                )
            )
            continue

        command = tokens[0]
        flags: list[str] = []
        idx = 1
        while idx < len(tokens):
            token = tokens[idx]
            if token == "--":
                idx += 1
                break
            if (
                token.startswith("-")
                and len(token) >= 2
                and not _NEGATIVE_INT_RE.match(token)
            ):
                flags.append(token)
                idx += 1
            else:
                break

        directives.append(
            TmuxDirective(
                command=command,
                flags=tuple(flags),
                args=tuple(tokens[idx:]),
                raw=stripped,
            )
        )

    return directives
