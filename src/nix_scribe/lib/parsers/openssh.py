import re
import shlex
from dataclasses import dataclass
from typing import Any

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
    val = raw_val.strip()
    if len(val) >= 2 and (
        (val.startswith('"') and val.endswith('"'))
        or (val.startswith("'") and val.endswith("'"))
    ):
        val = val[1:-1].strip()

    val_lower = val.lower()

    if directive_lower in BOOL_DIRECTIVES:
        if val_lower in ("yes", "true", "1", "on"):
            return True
        if val_lower in ("no", "false", "0", "off"):
            return False

    if directive_lower == "permitrootlogin":
        if val_lower in ("yes", "true", "1"):
            return True
        if val_lower in ("no", "false", "0"):
            return False
        return val

    if directive_lower in WHITESPACE_LIST_DIRECTIVES:
        # OpenSSH Allow/Deny directives accept multiple whitespace-separated entries per line.
        try:
            return shlex.split(raw_val)
        except ValueError:
            return raw_val.split()

    if directive_lower in INT_DIRECTIVES:
        try:
            return int(val)
        except ValueError:
            return val

    return val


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

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue

        match = _DIRECTIVE_RE.match(stripped)
        if not match:
            continue

        key_raw, val_raw = match.group(1), (match.group(2) or "").strip()
        dir_lower = key_raw.lower()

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

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue

        match = _DIRECTIVE_RE.match(stripped)
        if not match:
            continue

        key_raw, val_raw = match.group(1), match.group(2) or ""
        dir_lower = key_raw.lower()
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
