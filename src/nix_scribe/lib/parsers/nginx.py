"""Format-pure parser and AST formatter for nginx configuration files."""

from __future__ import annotations

import fnmatch
import logging
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.scalars import parse_int

logger = logging.getLogger(__name__)

_GLOB_CHARS_RE = re.compile(r"[*?\[\]]")
_NEEDS_QUOTE_RE = re.compile(r'[\s;{}#\'"]')

_UPSTREAM_BOOL_FLAGS = frozenset({"backup", "down", "resolve", "drain"})
_UPSTREAM_INT_KEYS = frozenset({"weight", "max_conns", "max_fails"})

_LISTEN_BOOL_FLAGS = {
    "ssl": "ssl",
    "default_server": "default_server",
    "default": "default_server",
    "http2": "http2",
    "quic": "quic",
    "reuseport": "reuseport",
    "proxy_protocol": "proxy_protocol",
}


@dataclass(frozen=True, slots=True)
class NginxDirective:
    """Single simple or block directive from an nginx config file."""

    name: str
    args: tuple[str, ...] = ()
    raw_args: str = ""
    children: tuple[NginxDirective, ...] | None = None

    @property
    def is_block(self) -> bool:
        return self.children is not None

    @property
    def value(self) -> str:
        """Joins unquoted directive arguments with single spaces."""
        return " ".join(self.args)


@dataclass(frozen=True, slots=True)
class NginxListen:
    """Parsed nginx ``listen`` directive parameters."""

    addr: str
    port: int | None
    ssl: bool = False
    default_server: bool = False
    http2: bool = False
    quic: bool = False
    reuseport: bool = False
    proxy_protocol: bool = False
    extra_parameters: tuple[str, ...] = ()


def parse_nginx_bool(value: str) -> bool | None:
    """Parses an nginx ``on`` / ``off`` boolean keyword."""
    lowered = value.strip().lower()
    if lowered == "on":
        return True
    if lowered == "off":
        return False
    return None


def _quote_arg(arg: str) -> str:
    if not arg or _NEEDS_QUOTE_RE.search(arg):
        escaped = arg.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return arg


def _format_directive_args(directive: NginxDirective) -> str:
    if directive.raw_args:
        return directive.raw_args
    return " ".join(_quote_arg(arg) for arg in directive.args)


def format_nginx_directive(directive: NginxDirective, indent: int = 0) -> str:
    """Formats a single NginxDirective back into valid nginx syntax."""
    pad = "  " * indent
    args_str = _format_directive_args(directive)
    head = f"{directive.name} {args_str}" if args_str else directive.name
    if directive.children is None:
        return f"{pad}{head};"
    if not directive.children:
        return f"{pad}{head} {{}}"
    inner = "\n".join(
        format_nginx_directive(child, indent + 1) for child in directive.children
    )
    return f"{pad}{head} {{\n{inner}\n{pad}}}"


def format_nginx_directives(
    directives: list[NginxDirective] | tuple[NginxDirective, ...],
    indent: int = 0,
) -> str:
    """Formats a sequence of NginxDirective nodes joined by newlines."""
    return "\n".join(format_nginx_directive(d, indent) for d in directives)


def _scan_tokens(content: str) -> list[tuple[str, str, str]]:
    """Scans nginx config into ``(kind, unquoted, raw)`` tokens."""
    tokens: list[tuple[str, str, str]] = []
    n = len(content)
    i = 0

    while i < n:
        ch = content[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "#":
            # In nginx, '#' starts a comment when it begins a token outside quotes.
            newline = content.find("\n", i)
            i = n if newline == -1 else newline + 1
            continue
        if ch == ";":
            tokens.append(("semi", ";", ";"))
            i += 1
            continue
        if ch == "{":
            tokens.append(("lbrace", "{", "{"))
            i += 1
            continue
        if ch == "}":
            tokens.append(("rbrace", "}", "}"))
            i += 1
            continue

        unquoted_chars: list[str] = []
        raw_start = i
        while i < n:
            cur = content[i]
            if cur in ('"', "'"):
                quote = cur
                i += 1
                while i < n and content[i] != quote:
                    if content[i] == "\\" and i + 1 < n:
                        nxt = content[i + 1]
                        if nxt == quote or nxt == "\\":
                            unquoted_chars.append(nxt)
                        else:
                            # Keep regex escapes such as \. intact inside quoted strings.
                            unquoted_chars.append("\\")
                            unquoted_chars.append(nxt)
                        i += 2
                        continue
                    unquoted_chars.append(content[i])
                    i += 1
                if i < n:
                    i += 1
                continue
            if cur.isspace() or cur in (";", "{", "}"):
                break
            if cur == "\\" and i + 1 < n:
                nxt = content[i + 1]
                if nxt in (";", "{", "}", " ", "\t", '"', "'", "\\", "#"):
                    unquoted_chars.append(nxt)
                else:
                    unquoted_chars.append("\\")
                    unquoted_chars.append(nxt)
                i += 2
                continue
            unquoted_chars.append(cur)
            i += 1

        tokens.append(("word", "".join(unquoted_chars), content[raw_start:i]))

    return tokens


def _parse_block(
    tokens: list[tuple[str, str, str]],
    index: int,
    *,
    expect_close: bool,
) -> tuple[list[NginxDirective], int]:
    directives: list[NginxDirective] = []
    current_args: list[str] = []
    current_raw: list[str] = []
    n = len(tokens)

    while index < n:
        kind, val, raw = tokens[index]
        if kind == "word":
            current_args.append(val)
            current_raw.append(raw)
            index += 1
        elif kind == "semi":
            if current_args:
                directives.append(
                    NginxDirective(
                        name=current_args[0],
                        args=tuple(current_args[1:]),
                        raw_args=" ".join(current_raw[1:]),
                    )
                )
                current_args.clear()
                current_raw.clear()
            index += 1
        elif kind == "lbrace":
            if not current_args:
                # Skip stray block without a header directive name.
                _, index = _parse_block(tokens, index + 1, expect_close=True)
                continue
            children, index = _parse_block(tokens, index + 1, expect_close=True)
            directives.append(
                NginxDirective(
                    name=current_args[0],
                    args=tuple(current_args[1:]),
                    raw_args=" ".join(current_raw[1:]),
                    children=tuple(children),
                )
            )
            current_args.clear()
            current_raw.clear()
        elif kind == "rbrace":
            if current_args:
                directives.append(
                    NginxDirective(
                        name=current_args[0],
                        args=tuple(current_args[1:]),
                        raw_args=" ".join(current_raw[1:]),
                    )
                )
                current_args.clear()
                current_raw.clear()
            if expect_close:
                return directives, index + 1
            logger.warning("Unexpected closing brace in nginx config")
            index += 1

    if current_args:
        logger.warning("Unterminated nginx directive %r", current_args[0])
    if expect_close:
        logger.warning("Unclosed block in nginx config")
    return directives, index


def parse_nginx_config(content: str) -> list[NginxDirective]:
    """Parses nginx configuration text into a list of NginxDirective nodes."""
    tokens = _scan_tokens(content)
    directives, _ = _parse_block(tokens, 0, expect_close=False)
    return directives


def _expand_glob_paths(
    context: SystemContext,
    pattern: str,
) -> list[str]:
    normalized = posixpath.normpath(pattern)
    if not _GLOB_CHARS_RE.search(normalized):
        return [normalized] if context.is_file(normalized) else []

    parts = [p for p in normalized.split("/") if p]
    candidates = ["/"]
    for part in parts:
        next_candidates: list[str] = []
        has_glob = bool(_GLOB_CHARS_RE.search(part))
        for base in candidates:
            if has_glob:
                if not context.is_dir(base):
                    continue
                for entry in context.list_directory(base):
                    if fnmatch.fnmatchcase(entry, part):
                        next_candidates.append(posixpath.join(base, entry))
            else:
                child = posixpath.join(base, part)
                if context.path_exists(child):
                    next_candidates.append(child)
        candidates = next_candidates
        if not candidates:
            break

    return [p for p in sorted(candidates) if context.is_file(p)]


def _is_within_base_dir(path: str, base_dir: str) -> bool:
    norm_base = posixpath.normpath(base_dir).rstrip("/")
    norm_path = posixpath.normpath(path)
    return norm_path == norm_base or norm_path.startswith(norm_base + "/")


def _expand_directives(
    context: SystemContext,
    directives: list[NginxDirective] | tuple[NginxDirective, ...],
    *,
    base_dir: str,
    active_stack: frozenset[str],
    depth: int,
    max_depth: int,
    skip_include: Callable[[str], bool] | None,
) -> list[NginxDirective]:
    expanded: list[NginxDirective] = []
    for directive in directives:
        if (
            directive.name == "include"
            and directive.children is None
            and directive.args
        ):
            raw_target = directive.args[0]
            if skip_include is not None and skip_include(raw_target):
                expanded.append(directive)
                continue
            # Nginx resolves relative include paths against the directory of nginx.conf.
            resolved = (
                posixpath.normpath(raw_target)
                if raw_target.startswith("/")
                else posixpath.normpath(posixpath.join(base_dir, raw_target))
            )
            if skip_include is not None and skip_include(resolved):
                expanded.append(directive)
                continue
            if not _is_within_base_dir(resolved, base_dir):
                expanded.append(directive)
                continue
            if depth >= max_depth:
                logger.warning("Max nginx include depth reached at %s", resolved)
                continue
            for inc_path in _expand_glob_paths(context, resolved):
                if inc_path in active_stack:
                    logger.warning("Skipping cyclic nginx include: %s", inc_path)
                    continue
                if skip_include is not None and skip_include(inc_path):
                    continue
                content = context.read_file(inc_path)
                if content is None:
                    continue
                parsed = parse_nginx_config(content)
                expanded.extend(
                    _expand_directives(
                        context,
                        parsed,
                        base_dir=base_dir,
                        active_stack=active_stack | {inc_path},
                        depth=depth + 1,
                        max_depth=max_depth,
                        skip_include=skip_include,
                    )
                )
            continue

        if directive.children is not None:
            new_children = _expand_directives(
                context,
                directive.children,
                base_dir=base_dir,
                active_stack=active_stack,
                depth=depth,
                max_depth=max_depth,
                skip_include=skip_include,
            )
            expanded.append(
                NginxDirective(
                    name=directive.name,
                    args=directive.args,
                    raw_args=directive.raw_args,
                    children=tuple(new_children),
                )
            )
        else:
            expanded.append(directive)

    return expanded


def load_nginx_config(
    context: SystemContext,
    entry_path: str = "/etc/nginx/nginx.conf",
    *,
    base_dir: str | None = None,
    max_depth: int = 16,
    skip_include: Callable[[str], bool] | None = None,
) -> list[NginxDirective]:
    """Reads, parses, and recursively expands ``include`` directives within ``base_dir``."""
    norm_entry = posixpath.normpath(entry_path)
    norm_base = posixpath.normpath(base_dir or posixpath.dirname(norm_entry))
    content = context.read_file(norm_entry)
    if content is None:
        return []
    parsed = parse_nginx_config(content)
    return _expand_directives(
        context,
        parsed,
        base_dir=norm_base,
        active_stack=frozenset({norm_entry}),
        depth=0,
        max_depth=max_depth,
        skip_include=skip_include,
    )


def _split_listen_target(target: str) -> tuple[str, int | None] | None:
    if target.startswith("unix:"):
        return target, None

    if target.startswith("["):
        close_idx = target.find("]")
        if close_idx == -1:
            return None
        addr = target[: close_idx + 1]
        rest = target[close_idx + 1 :]
        if not rest:
            return addr, None
        if not rest.startswith(":"):
            return None
        port = parse_int(rest[1:], minimum=1, maximum=65535)
        if port is None:
            return None
        return addr, port

    if ":" in target:
        host, port_str = target.rsplit(":", 1)
        port = parse_int(port_str, minimum=1, maximum=65535)
        if port is None:
            return None
        addr = "0.0.0.0" if host in ("", "*") else host
        return addr, port

    if target.isdigit():
        maybe_port = parse_int(target, minimum=1, maximum=65535)
        if maybe_port is None:
            return None
        return "0.0.0.0", maybe_port

    addr = "0.0.0.0" if target == "*" else target
    return addr, None


def parse_nginx_listen(args: tuple[str, ...]) -> NginxListen | None:
    """Parses an nginx ``listen`` directive's arguments into a structured spec."""
    if not args:
        return None

    split = _split_listen_target(args[0])
    if split is None:
        return None
    addr, port = split

    flags = {
        "ssl": False,
        "default_server": False,
        "http2": False,
        "quic": False,
        "reuseport": False,
        "proxy_protocol": False,
    }
    extra: list[str] = []

    for token in args[1:]:
        mapped = _LISTEN_BOOL_FLAGS.get(token)
        if mapped is not None:
            flags[mapped] = True
        else:
            extra.append(token)

    return NginxListen(
        addr=addr,
        port=port,
        ssl=flags["ssl"],
        default_server=flags["default_server"],
        http2=flags["http2"],
        quic=flags["quic"],
        reuseport=flags["reuseport"],
        proxy_protocol=flags["proxy_protocol"],
        extra_parameters=tuple(extra),
    )


def parse_nginx_upstream_server(
    args: tuple[str, ...],
) -> tuple[str, dict[str, bool | int | str]] | None:
    """Parses an nginx upstream ``server`` directive into ``(address, params)``."""
    if not args:
        return None
    address = args[0]
    params: dict[str, bool | int | str] = {}
    for token in args[1:]:
        if "=" in token:
            key, val = token.split("=", 1)
            if key in _UPSTREAM_INT_KEYS:
                parsed_int = parse_int(val)
                params[key] = parsed_int if parsed_int is not None else val
            else:
                params[key] = val
        elif token in _UPSTREAM_BOOL_FLAGS:
            params[token] = True
    return address, params
