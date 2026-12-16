import posixpath
import re
import shlex

_COMMAND_HEAD_RE = re.compile(
    r"""^(?:"([^"\\]+)"|'([^']+)'|([^\s'"]+))(.*)$""",
    re.DOTALL,
)
_SHELL_CONTROL_TOKENS = frozenset({"&&", "||", ";", "|", ">", ">>", "<"})


def split_command_head(command: str) -> tuple[str, str] | None:
    """Split a shell command into (executable basename, raw trailing argument string).

    Returns None for empty commands or commands prefixed with environment assignments.
    """
    stripped = command.strip()
    if not stripped:
        return None

    match = _COMMAND_HEAD_RE.match(stripped)
    if match is None:
        return None

    token = match.group(1) or match.group(2) or match.group(3)
    rest = match.group(4)
    if not token or "=" in token:
        return None

    return posixpath.basename(token), rest


def command_mentions_binary(command: str, binary: str) -> bool:
    """Return True if any command token resolves to the given executable basename."""
    if not command.strip():
        return False

    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()

    return any(posixpath.basename(tok) == binary for tok in tokens)


def parse_cage_regreet_args(command: str) -> list[str] | None:
    """Extract cage CLI arguments from a `[dbus-run-session] cage [args...] [--] regreet` command.

    Returns None when the command uses another compositor, shell operators, or extra flags to regreet.
    """
    stripped = command.strip()
    if not stripped or "\n" in stripped:
        return None

    try:
        tokens = shlex.split(stripped)
    except ValueError:
        return None

    if not tokens or any(tok in _SHELL_CONTROL_TOKENS for tok in tokens):
        return None

    idx = 0
    if posixpath.basename(tokens[idx]) == "dbus-run-session":
        idx += 1
        if idx < len(tokens) and tokens[idx] == "--":
            idx += 1

    if idx >= len(tokens) or posixpath.basename(tokens[idx]) != "cage":
        return None

    rest = tokens[idx + 1 :]
    if not rest or posixpath.basename(rest[-1]) != "regreet":
        return None

    args = rest[:-1]
    if args and args[-1] == "--":
        args = args[:-1]
    if "--" in args:
        return None

    return args


def parse_gtk_font(font_spec: str) -> tuple[str, int | None]:
    """Split a GTK/Pango font description like 'Cantarell 16' into (family, positive size)."""
    stripped = font_spec.strip()
    if not stripped:
        return "", None

    parts = stripped.rsplit(None, 1)
    if len(parts) == 2 and parts[1].isdigit():
        size = int(parts[1])
        if size > 0:
            return parts[0].strip(), size

    return stripped, None
