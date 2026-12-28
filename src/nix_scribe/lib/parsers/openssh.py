import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.parsers.text import (
    iter_active_lines,
    split_shell_tokens,
    strip_quotes,
)

_DIRECTIVE_RE = re.compile(r"^\s*([A-Za-z0-9_@.-]+)(?:[\s=]+(.*))?$")

_SECTION_KEYWORDS = {
    "host": "Host",
    "match": "Match",
}

BOOL_DIRECTIVES = {
    "passwordauthentication",
    "kbdinteractiveauthentication",
    "challengeresponseauthentication",
    "x11forwarding",
    "usedns",
    "printmotd",
    "strictmodes",
    "pubkeyauthentication",
    "allowagentforwarding",
    "allowtcpforwarding",
    "forwardx11",
    "forwardagent",
}

INT_DIRECTIVES = {
    "port",
    "clientaliveinterval",
    "clientalivecountmax",
    "serveraliveinterval",
    "serveralivecountmax",
}

LIST_DIRECTIVES = {
    "port",
    "hostkey",
    "authorizedkeysfile",
    "allowusers",
    "allowgroups",
    "denyusers",
    "denygroups",
    "ciphers",
    "macs",
    "kexalgorithms",
}

WHITESPACE_LIST_DIRECTIVES = {
    "allowusers",
    "allowgroups",
    "denyusers",
    "denygroups",
}

CANONICAL_KEYS = {
    "port": "Port",
    "permitrootlogin": "PermitRootLogin",
    "passwordauthentication": "PasswordAuthentication",
    "kbdinteractiveauthentication": "KbdInteractiveAuthentication",
    "challengeresponseauthentication": "ChallengeResponseAuthentication",
    "x11forwarding": "X11Forwarding",
    "banner": "Banner",
    "gatewayports": "GatewayPorts",
    "loglevel": "LogLevel",
    "usedns": "UseDns",
    "printmotd": "PrintMotd",
    "strictmodes": "StrictModes",
    "hostkey": "HostKey",
    "authorizedkeysfile": "AuthorizedKeysFile",
    "allowusers": "AllowUsers",
    "allowgroups": "AllowGroups",
    "denyusers": "DenyUsers",
    "denygroups": "DenyGroups",
    "ciphers": "Ciphers",
    "macs": "Macs",
    "kexalgorithms": "KexAlgorithms",
    "forwardx11": "ForwardX11",
    "forwardagent": "ForwardAgent",
    "addkeystoagent": "AddKeysToAgent",
}


def _parse_value(directive_lower: str, raw_val: str) -> Any:
    val = strip_quotes(raw_val.strip()).strip()

    if directive_lower in BOOL_DIRECTIVES:
        parsed_bool = parse_bool(val)
        if parsed_bool is not None:
            return parsed_bool

    if directive_lower == "permitrootlogin":
        if val.lower() in ("yes", "true", "1"):
            return True
        if val.lower() in ("no", "false", "0"):
            return False
        return val

    if directive_lower in WHITESPACE_LIST_DIRECTIVES:
        # OpenSSH Allow/Deny directives accept multiple whitespace-separated entries per line.
        return split_shell_tokens(raw_val)

    if directive_lower in INT_DIRECTIVES:
        parsed_int = parse_int(val)
        return parsed_int if parsed_int is not None else val

    return val


def _iter_directives(content: str) -> Iterator[tuple[str, str, str]]:
    """Yields (raw_key, lowered_key, raw_value) for active OpenSSH config lines."""
    for stripped in iter_active_lines(content, comment_prefixes=("#", ";")):
        match = _DIRECTIVE_RE.match(stripped)
        if not match:
            continue
        key_raw = match.group(1)
        val_raw = (match.group(2) or "").strip()
        yield key_raw, key_raw.lower(), val_raw


@dataclass(frozen=True)
class OpenSshDirective:
    """A single key/value directive from an OpenSSH configuration file."""

    key: str
    value: Any
    raw_value: str


@dataclass(frozen=True)
class OpenSshBlock:
    """A Host/Match section (or global preamble when keyword is None)."""

    keyword: str | None
    pattern: str | None
    directives: tuple[OpenSshDirective, ...]


def parse_openssh_blocks(content: str) -> dict[str, list[OpenSshBlock]]:
    """Parse OpenSSH config text into ordered global and Host/Match blocks."""
    blocks: list[OpenSshBlock] = []
    current_keyword: str | None = None
    current_pattern: str | None = None
    current_directives: list[OpenSshDirective] = []

    def _flush() -> None:
        if current_keyword is not None or current_directives:
            blocks.append(
                OpenSshBlock(
                    keyword=current_keyword,
                    pattern=current_pattern,
                    directives=tuple(current_directives),
                )
            )

    for key_raw, dir_lower, val_raw in _iter_directives(content):
        if dir_lower in _SECTION_KEYWORDS:
            _flush()
            current_keyword = _SECTION_KEYWORDS[dir_lower]
            current_pattern = val_raw
            current_directives = []
            continue

        key_canonical = CANONICAL_KEYS.get(dir_lower, key_raw)
        current_directives.append(
            OpenSshDirective(
                key=key_canonical,
                value=_parse_value(dir_lower, val_raw),
                raw_value=val_raw,
            )
        )

    _flush()
    return {"blocks": blocks}


def parse_openssh_config(content: str) -> dict[str, Any]:
    """
    Parses OpenSSH sshd_config or ssh_config text into a dictionary of directive keys and values.
    """
    result: dict[str, Any] = {}

    for key_raw, dir_lower, val_raw in _iter_directives(content):
        key_canonical = CANONICAL_KEYS.get(dir_lower, key_raw)
        parsed_val = _parse_value(dir_lower, val_raw)

        if dir_lower in LIST_DIRECTIVES:
            if key_canonical not in result:
                result[key_canonical] = []
            elif not isinstance(result[key_canonical], list):
                result[key_canonical] = [result[key_canonical]]

            if isinstance(parsed_val, list):
                result[key_canonical].extend(parsed_val)
            else:
                result[key_canonical].append(parsed_val)
        else:
            result[key_canonical] = parsed_val

    return result
