"""Format-pure parser for extracting structured settings from zsh startup files."""

import re
from dataclasses import dataclass, field

from nix_scribe.lib.parsers.scalars import parse_int

# Skip flag aliases (-g, -s, etc.) by disallowing a leading hyphen in the alias name.
_ALIAS_RE = re.compile(
    r"^alias(?:\s+--)?\s+([A-Za-z0-9_.:+][A-Za-z0-9_.:+-]*)=(?:(['\"])(.*?)\2|([^\s;#]+))"
)
_SOURCE_RE = re.compile(r"^(?:source|\.)\s+(?:(['\"])(.*?)\1|([^\s;#]+))")
_SCALAR_ASSIGN_RE = re.compile(
    r"^(?:export\s+)?(HISTSIZE|SAVEHIST|HISTFILE|ZSH_THEME)=(?:(['\"])(.*?)\2|([^\s;#]+))"
)
_PLUGINS_START_RE = re.compile(r"^(?:export\s+)?plugins=\((.*)$")
_SETOPT_RE = re.compile(r"^setopt(?:\s+--)?\s+(.*)$")
_COMPINIT_RE = re.compile(r"\bcompinit\b")
_BASHCOMPINIT_RE = re.compile(r"\bbashcompinit\b")


@dataclass
class ZshRcConfig:
    """Structured settings extracted from a zsh startup/rc file."""

    aliases: dict[str, str] = field(default_factory=dict)
    sourced_paths: list[str] = field(default_factory=list)
    set_options: list[str] = field(default_factory=list)
    hist_size: int | None = None
    save_hist: int | None = None
    hist_file: str | None = None
    enable_compinit: bool = False
    enable_bashcompinit: bool = False
    oh_my_zsh_theme: str | None = None
    oh_my_zsh_plugins: list[str] = field(default_factory=list)


def _strip_comment(text: str) -> str:
    """Strip an unquoted trailing '#' comment from a single token fragment."""
    return text.split("#", 1)[0].strip()


def _extract_value(quoted: str | None, unquoted: str | None) -> str:
    return quoted if quoted is not None else (unquoted or "")


def parse_zsh_rc(content: str) -> ZshRcConfig:
    """Parse aliases, sourced files, history vars, completion, and OMZ metadata."""
    cfg = ZshRcConfig()
    in_plugins = False

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        if in_plugins:
            before_close, found_close, _ = line.partition(")")
            for token in _strip_comment(before_close).split():
                if token and token not in cfg.oh_my_zsh_plugins:
                    cfg.oh_my_zsh_plugins.append(token)
            if found_close:
                in_plugins = False
            continue

        plugins_match = _PLUGINS_START_RE.match(line)
        if plugins_match:
            rest = plugins_match.group(1)
            before_close, found_close, _ = rest.partition(")")
            for token in _strip_comment(before_close).split():
                if token and token not in cfg.oh_my_zsh_plugins:
                    cfg.oh_my_zsh_plugins.append(token)
            if not found_close:
                in_plugins = True
            continue

        alias_match = _ALIAS_RE.match(line)
        if alias_match:
            name, _, quoted_val, unquoted_val = alias_match.groups()
            cfg.aliases[name] = _extract_value(quoted_val, unquoted_val)
            continue

        source_match = _SOURCE_RE.match(line)
        if source_match:
            _, quoted_path, unquoted_path = source_match.groups()
            path = _extract_value(quoted_path, unquoted_path)
            if path:
                cfg.sourced_paths.append(path)
            continue

        setopt_match = _SETOPT_RE.match(line)
        if setopt_match:
            for token in _strip_comment(setopt_match.group(1)).split():
                if token.startswith("-"):
                    continue
                normalized = token.strip("'\"").upper()
                if normalized and normalized not in cfg.set_options:
                    cfg.set_options.append(normalized)
            continue

        assign_match = _SCALAR_ASSIGN_RE.match(line)
        if assign_match:
            key, _, quoted_val, unquoted_val = assign_match.groups()
            value = _extract_value(quoted_val, unquoted_val)
            if key == "HISTSIZE":
                parsed = parse_int(value)
                if parsed is not None and parsed > 0:
                    cfg.hist_size = parsed
            elif key == "SAVEHIST":
                parsed = parse_int(value)
                if parsed is not None and parsed > 0:
                    cfg.save_hist = parsed
            elif key == "HISTFILE" and value:
                cfg.hist_file = value
            elif key == "ZSH_THEME" and value:
                cfg.oh_my_zsh_theme = value
            continue

        uncommented = _strip_comment(line)
        if _BASHCOMPINIT_RE.search(uncommented):
            cfg.enable_bashcompinit = True
        if _COMPINIT_RE.search(uncommented):
            cfg.enable_compinit = True

    return cfg
