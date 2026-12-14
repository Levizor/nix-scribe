import shlex
from typing import Any


def _strip_inline_comment(value: str) -> str:
    """Strips unquoted inline '#' or ';' comments from a PulseAudio config value."""
    in_quote: str | None = None
    for idx, ch in enumerate(value):
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
        elif ch in ("#", ";"):
            return value[:idx].strip()
    return value.strip()


def parse_pulse_conf(content: str) -> dict[str, str]:
    """Parses PulseAudio key-value config files (daemon.conf, client.conf)."""
    result: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", ".")):
            continue
        if "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = _strip_inline_comment(raw_value)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        result[key] = value
    return result


def parse_pulse_script(content: str) -> dict[str, Any]:
    """Parses PulseAudio startup scripts (default.pa, system.pa) for load-module entries."""
    modules: list[dict[str, Any]] = []
    buffered = ""

    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if not buffered and (not stripped or stripped.startswith("#")):
            continue

        if stripped.endswith("\\"):
            buffered += stripped[:-1] + " "
            continue

        line = (buffered + stripped).strip()
        buffered = ""

        if not line or line.startswith(("#", ".")):
            continue

        try:
            tokens = shlex.split(line, comments=True, posix=True)
        except ValueError:
            tokens = line.split()

        if len(tokens) < 2 or tokens[0] != "load-module":
            continue

        name = tokens[1]
        raw_args = tokens[2:]
        args: dict[str, str] = {}
        for token in raw_args:
            if "=" in token:
                arg_key, arg_val = token.split("=", 1)
                if arg_key:
                    args[arg_key] = arg_val

        modules.append({"name": name, "args": args, "raw_args": raw_args})

    if not modules:
        return {}
    return {"modules": modules}


def format_pulse_conf(entries: dict[str, str]) -> str:
    """Formats key-value entries in PulseAudio .conf syntax."""
    return "\n".join(f"{key} = {value}" for key, value in entries.items())


def parse_pulse_port(raw: str) -> int | None:
    """Parses a PulseAudio TCP port string in the valid 0-65535 range."""
    try:
        port = int(raw.strip())
    except ValueError:
        return None
    return port if 0 <= port <= 65535 else None


def parse_pulse_list(raw: str) -> list[str]:
    """Parses a semicolon-delimited PulseAudio module argument list."""
    return [item.strip() for item in raw.split(";") if item.strip()]
