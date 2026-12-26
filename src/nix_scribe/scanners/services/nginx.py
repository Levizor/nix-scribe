"""Scan nginx configuration across Ubuntu, Fedora, and Arch layouts.

Checks `nginx.service` and reads `/etc/nginx/nginx.conf`, expanding in-tree `include`
directives (`conf.d/*.conf`, `sites-enabled/*`, `default.d/*.conf`, `snippets/*`).
Skips distro plumbing (`mime.types`, `modules-enabled`, `modules.d`, stock `user`
www-data/http, `pid`, default logs, and untouched stock welcome vhosts).
Maps structured `virtualHosts`, `locations`, and `upstreams` instead of verbatim
`config`/`httpConfig` (which are mutually exclusive with `virtualHosts` in NixOS).
"""

from __future__ import annotations

import fnmatch
import logging
import posixpath
import re
from collections.abc import Callable

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.nginx import (
    NginxDirective,
    NginxListen,
    format_nginx_directives,
    parse_nginx_bool,
    parse_nginx_config,
    parse_nginx_listen,
    parse_nginx_upstream_server,
)
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.nginx import (
    Nginx,
    NginxUpstreamsEntry,
    NginxVirtualHostsEntry,
    NginxVirtualHostsEntryListenItem,
    NginxVirtualHostsEntryLocationsEntry,
)

logger = logging.getLogger(__name__)

nginx = Scanner("services.nginx", phase=ScannerPhase.NORMAL)

SERVICE_UNIT = "nginx.service"
NGINX_CONF_DIR = "/etc/nginx"
NGINX_CONF_PATH = "/etc/nginx/nginx.conf"
FALLBACK_INCLUDE_DIRS = ("/etc/nginx/conf.d", "/etc/nginx/sites-enabled")
MAX_INCLUDE_DEPTH = 16

_GLOB_CHARS_RE = re.compile(r"[*?\[\]]")

# Skip distro default users (www-data, http); keep "nginx" for --defaults filtering.
STOCK_DISTRO_USERS = frozenset({"www-data", "http"})
SKIPPED_INCLUDE_BASENAMES = frozenset(
    {
        "mime.types",
        "fastcgi.conf",
        "fastcgi_params",
        "uwsgi_params",
        "scgi_params",
        "koi-utf",
        "koi-win",
        "win-utf",
    }
)
SKIPPED_INCLUDE_PREFIXES = (
    "/etc/nginx/modules-enabled/",
    "/etc/nginx/modules.d/",
    "/usr/share/nginx/modules/",
    "modules-enabled/",
    "modules.d/",
)
DEFAULT_LOG_PATHS = frozenset(
    {
        "/var/log/nginx/access.log",
        "/var/log/nginx/error.log",
        "logs/access.log",
        "logs/error.log",
    }
)
_HTTP_INT_OPTIONS = {
    "server_names_hash_bucket_size": "serverNamesHashBucketSize",
    "server_names_hash_max_size": "serverNamesHashMaxSize",
    "map_hash_bucket_size": "mapHashBucketSize",
    "map_hash_max_size": "mapHashMaxSize",
    "types_hash_max_size": "typesHashMaxSize",
}


def _should_skip_include(target: str) -> bool:
    norm = posixpath.normpath(target)
    if norm.startswith(SKIPPED_INCLUDE_PREFIXES) or target.startswith(
        SKIPPED_INCLUDE_PREFIXES
    ):
        return True
    if posixpath.basename(norm) in SKIPPED_INCLUDE_BASENAMES:
        return True
    return False


def _is_default_log(args: tuple[str, ...]) -> bool:
    return bool(args) and args[0] in DEFAULT_LOG_PATHS


def _has_websocket_upgrade_pair(
    directives: tuple[NginxDirective, ...],
) -> tuple[bool, bool]:
    """Returns (has_pair, has_http_11) for nginx WebSocket proxy headers."""
    has_upgrade = False
    has_connection = False
    has_http_11 = False
    for d in directives:
        if d.is_block:
            continue
        if d.name == "proxy_set_header" and len(d.args) >= 2:
            header = d.args[0].lower()
            val = d.args[1].lower()
            if header == "upgrade" and "$http_upgrade" in val:
                has_upgrade = True
            elif header == "connection" and (
                "upgrade" in val or val == "$connection_upgrade"
            ):
                has_connection = True
        elif d.name == "proxy_http_version" and d.args and d.args[0] == "1.1":
            has_http_11 = True
    return (has_upgrade and has_connection), has_http_11


def _has_disabled_auth_basic(directives: tuple[NginxDirective, ...]) -> bool:
    return any(
        not d.is_block and d.name == "auth_basic" and d.args and d.args[0] == "off"
        for d in directives
    )


def _is_absolute_path(value: str) -> bool:
    return value.startswith("/")


def _raw_value(directive: NginxDirective) -> str:
    return directive.raw_args or directive.value


def _is_regex_location(directive: NginxDirective) -> bool:
    return bool(directive.args) and directive.args[0] in ("~", "~*")


def _map_location(
    block: NginxDirective,
) -> NginxVirtualHostsEntryLocationsEntry | None:
    children = block.children or ()
    loc = NginxVirtualHostsEntryLocationsEntry()
    extra: list[NginxDirective] = []

    has_ws, has_http_11 = _has_websocket_upgrade_pair(children)
    if has_ws:
        loc.proxyWebsockets = True
    auth_disabled = _has_disabled_auth_basic(children)

    for d in children:
        if d.is_block:
            extra.append(d)
            continue
        if d.name == "include" and _should_skip_include(d.value):
            continue
        if d.name == "proxy_pass" and d.args:
            loc.proxyPass = d.args[0]
        elif d.name == "uwsgi_pass" and d.args:
            loc.uwsgiPass = d.args[0]
        elif d.name == "root" and d.args:
            if _is_absolute_path(d.args[0]):
                loc.root = d.args[0]
            else:
                extra.append(d)
        elif d.name == "alias" and d.args:
            if _is_absolute_path(d.args[0]):
                loc.alias = d.args[0]
            else:
                extra.append(d)
        elif d.name == "index" and d.args:
            loc.index = _raw_value(d)
        elif d.name == "try_files" and d.args:
            loc.tryFiles = _raw_value(d)
        elif d.name == "return" and d.args:
            raw_ret = _raw_value(d)
            if len(d.args) == 1:
                parsed_code = parse_int(d.args[0])
                loc.return_ = parsed_code if parsed_code is not None else raw_ret
            else:
                loc.return_ = raw_ret
        elif d.name == "auth_basic_user_file" and d.args:
            if not auth_disabled and _is_absolute_path(d.args[0]):
                loc.basicAuthFile = d.args[0]
            else:
                extra.append(d)
        elif d.name == "auth_basic":
            if not auth_disabled and any(
                c.name == "auth_basic_user_file"
                and c.args
                and _is_absolute_path(c.args[0])
                for c in children
            ):
                # NixOS emits `auth_basic secured;` automatically with basicAuthFile.
                continue
            extra.append(d)
        elif (
            has_ws
            and d.name == "proxy_http_version"
            and has_http_11
            and d.args
            and d.args[0] == "1.1"
        ):
            continue
        elif (
            has_ws
            and d.name == "proxy_set_header"
            and len(d.args) >= 2
            and d.args[0].lower() in ("upgrade", "connection")
        ):
            continue
        else:
            extra.append(d)

    # Resolve NixOS mutual-exclusion assertions regardless of directive order.
    if loc.proxyPass is not None and loc.uwsgiPass is not None:
        logger.warning(
            "Ignoring uwsgi_pass alongside proxy_pass in location %s",
            _raw_value(block),
        )
        loc.uwsgiPass = None
    if loc.root is not None and loc.alias is not None:
        logger.warning(
            "Ignoring alias alongside root in location %s",
            _raw_value(block),
        )
        loc.alias = None

    if extra:
        loc.extraConfig = format_nginx_directives(extra)

    return loc if loc.configured_fields() else None


def _is_stock_default_server(
    server_names: list[str],
    children: tuple[NginxDirective, ...],
) -> bool:
    """Detects unmodified Ubuntu, Fedora, and Arch default welcome server blocks."""
    has_ssl = any(
        d.name in ("ssl_certificate", "ssl_certificate_key", "ssl_reject_handshake")
        for d in children
    )
    if has_ssl:
        return False

    non_listen = [
        d
        for d in children
        if d.name not in ("listen", "server_name")
        and not (d.name == "include" and _should_skip_include(d.value))
    ]

    if server_names == ["_"]:
        # Fedora stock default vhost: empty server block with /usr/share/nginx/html root.
        if (
            len(non_listen) == 1
            and non_listen[0].name == "root"
            and non_listen[0].value == "/usr/share/nginx/html"
        ):
            return True
        # Ubuntu stock sites-available/default: /var/www/html + index.nginx-debian.html.
        has_debian_index = any(
            d.name == "index" and "index.nginx-debian.html" in d.args
            for d in non_listen
        )
        allowed = {"root", "index", "location"}
        if has_debian_index and all(d.name in allowed for d in non_listen):
            roots = [d.value for d in non_listen if d.name == "root"]
            locs = [d for d in non_listen if d.name == "location"]
            if (
                roots == ["/var/www/html"]
                and len(locs) == 1
                and locs[0].value == "/"
                and locs[0].children is not None
                and len(locs[0].children) == 1
                and locs[0].children[0].name == "try_files"
            ):
                return True

    if server_names == ["localhost"]:
        # Arch stock default vhost: /usr/share/nginx/html + /50x.html error page.
        locs = [d for d in non_listen if d.name == "location"]
        others = [d for d in non_listen if d.name != "location"]
        if (
            len(others) == 1
            and others[0].name == "error_page"
            and "500" in others[0].args
            and "/50x.html" in others[0].args
            and {loc.value for loc in locs} == {"/", "= /50x.html"}
            and all(
                loc.children
                and all(
                    c.name == "root"
                    and c.value == "/usr/share/nginx/html"
                    or c.name == "index"
                    and c.value == "index.html index.htm"
                    for c in loc.children
                )
                for loc in locs
            )
        ):
            return True

    return False


def _map_server(
    block: NginxDirective,
) -> tuple[str, NginxVirtualHostsEntry] | None:
    children = block.children or ()
    server_names: list[str] = []
    listens: list[NginxListen] = []
    vhost = NginxVirtualHostsEntry()
    locations: dict[str, NginxVirtualHostsEntryLocationsEntry] = {}
    regex_loc_keys: list[str] = []
    extra: list[NginxDirective] = []

    ssl_cert: str | None = None
    ssl_cert_key: str | None = None
    ssl_trusted_cert: str | None = None
    reject_ssl = False
    http2_flag: bool | None = None
    auth_disabled = _has_disabled_auth_basic(children)

    for d in children:
        if d.is_block and d.name == "location":
            loc_key = _raw_value(d)
            if loc_key:
                mapped_loc = _map_location(d)
                if mapped_loc is not None:
                    locations[loc_key] = mapped_loc
                    if _is_regex_location(d) and loc_key not in regex_loc_keys:
                        regex_loc_keys.append(loc_key)
            continue
        if d.is_block:
            extra.append(d)
            continue
        if d.name == "include" and _should_skip_include(d.value):
            continue
        if d.name == "server_name" and d.args:
            server_names.extend(d.args)
        elif d.name == "listen" and d.args:
            parsed_listen = parse_nginx_listen(d.args)
            if parsed_listen is not None:
                listens.append(parsed_listen)
            else:
                extra.append(d)
        elif d.name == "root" and d.args:
            if _is_absolute_path(d.args[0]):
                vhost.root = d.args[0]
            else:
                extra.append(d)
        elif d.name == "ssl_certificate" and d.args:
            if _is_absolute_path(d.args[0]):
                ssl_cert = d.args[0]
            else:
                extra.append(d)
        elif d.name == "ssl_certificate_key" and d.args:
            if _is_absolute_path(d.args[0]):
                ssl_cert_key = d.args[0]
            else:
                extra.append(d)
        elif d.name == "ssl_trusted_certificate" and d.args:
            if _is_absolute_path(d.args[0]):
                ssl_trusted_cert = d.args[0]
            else:
                extra.append(d)
        elif d.name == "ssl_reject_handshake" and d.args:
            parsed_b = parse_nginx_bool(d.args[0])
            if parsed_b is True:
                reject_ssl = True
            elif parsed_b is None:
                extra.append(d)
        elif d.name == "http2" and d.args:
            parsed_b = parse_nginx_bool(d.args[0])
            if parsed_b is not None:
                http2_flag = parsed_b
            else:
                extra.append(d)
        elif d.name == "auth_basic_user_file" and d.args:
            if not auth_disabled and _is_absolute_path(d.args[0]):
                vhost.basicAuthFile = d.args[0]
            else:
                extra.append(d)
        elif d.name == "auth_basic":
            if not auth_disabled and any(
                c.name == "auth_basic_user_file"
                and c.args
                and _is_absolute_path(c.args[0])
                for c in children
            ):
                continue
            extra.append(d)
        elif d.name in ("access_log", "error_log") and _is_default_log(d.args):
            continue
        else:
            extra.append(d)

    if _is_stock_default_server(server_names, children):
        return None

    if not server_names or server_names[0] == "_":
        vhost_key = "default"
        if server_names and server_names[0] == "_":
            vhost.serverName = "_"
        if len(server_names) > 1:
            vhost.serverAliases = server_names[1:]
    else:
        vhost_key = server_names[0]
        if len(server_names) > 1:
            vhost.serverAliases = server_names[1:]

    has_cert = ssl_cert is not None and ssl_cert_key is not None
    if ssl_cert is not None and ssl_cert_key is None:
        logger.warning(
            "Skipping ssl_certificate without ssl_certificate_key on vhost %s",
            vhost_key,
        )
    elif ssl_cert_key is not None and ssl_cert is None:
        logger.warning(
            "Skipping ssl_certificate_key without ssl_certificate on vhost %s",
            vhost_key,
        )

    has_listen_ssl = any(ls.ssl for ls in listens)
    has_listen_http = any(not ls.ssl and not ls.quic for ls in listens)
    has_listen_ssl_http2 = any(ls.ssl and ls.http2 for ls in listens)
    ssl_endpoints = (
        {(ls.addr, ls.port) for ls in listens if ls.ssl} if has_cert else set()
    )
    has_matching_quic = any(
        ls.quic and (ls.addr, ls.port) in ssl_endpoints for ls in listens
    )

    hoist_default = bool(listens) and all(ls.default_server for ls in listens)
    non_unix_listens = [ls for ls in listens if not ls.addr.startswith("unix:")]
    hoist_reuseport = bool(non_unix_listens) and all(
        ls.reuseport for ls in non_unix_listens
    )

    if hoist_default:
        vhost.default = True
    if hoist_reuseport:
        vhost.reuseport = True

    if has_cert:
        if reject_ssl:
            logger.warning(
                "Dropping ssl_reject_handshake on vhost %s: certificate/key pair is configured",
                vhost_key,
            )
        vhost.sslCertificate = ssl_cert
        vhost.sslCertificateKey = ssl_cert_key
        if ssl_trusted_cert is not None:
            vhost.sslTrustedCertificate = ssl_trusted_cert
        # NixOS only emits ssl_certificate directives when addSSL/onlySSL/forceSSL is set.
        if has_listen_ssl and not has_listen_http:
            vhost.onlySSL = True
        else:
            vhost.addSSL = True
        if http2_flag is not None:
            vhost.http2 = http2_flag
        elif has_listen_ssl_http2:
            vhost.http2 = True
        if has_matching_quic:
            vhost.quic = True
    elif reject_ssl:
        vhost.rejectSSL = True
    elif has_listen_ssl:
        logger.warning(
            "Stripping ssl flag from listen on vhost %s: no certificate/key pair found",
            vhost_key,
        )

    listen_items: list[NginxVirtualHostsEntryListenItem] = []
    for ls in listens:
        # NixOS generates the UDP QUIC listener automatically only for matching SSL endpoints.
        if ls.quic and not ls.ssl and has_cert and (ls.addr, ls.port) in ssl_endpoints:
            continue
        item = NginxVirtualHostsEntryListenItem(addr=ls.addr)
        if ls.port is not None:
            item.port = ls.port
        if ls.ssl and (has_cert or reject_ssl):
            item.ssl = True
        if ls.proxy_protocol:
            item.proxyProtocol = True

        extra_params = list(ls.extra_parameters)
        if ls.default_server and not hoist_default:
            extra_params.append("default_server")
        if ls.reuseport and not hoist_reuseport:
            extra_params.append("reuseport")
        if ls.quic and not (has_cert and (ls.addr, ls.port) in ssl_endpoints):
            extra_params.append("quic")
        if ls.http2 and not ls.ssl:
            extra_params.append("http2")
        if extra_params:
            item.extraParameters = extra_params
        listen_items.append(item)

    if len(regex_loc_keys) > 1:
        # NixOS sorts locations alphabetically unless priority preserves regex config order.
        for idx, loc_key in enumerate(regex_loc_keys):
            locations[loc_key].priority = 1000 + idx

    if listen_items:
        vhost.listen = listen_items
    if locations:
        vhost.locations = locations
    if extra:
        vhost.extraConfig = format_nginx_directives(extra)

    return vhost_key, vhost


def _map_upstream(block: NginxDirective) -> tuple[str, NginxUpstreamsEntry] | None:
    if not block.args:
        return None
    name = block.args[0]
    entry = NginxUpstreamsEntry()
    servers: dict[str, object] = {}
    extra: list[NginxDirective] = []

    for d in block.children or ():
        if not d.is_block and d.name == "server":
            parsed = parse_nginx_upstream_server(d.args)
            if parsed is not None:
                addr, params = parsed
                # Empty dicts are dropped by the emitter; raw "{}" preserves parameterless servers.
                servers[addr] = params if params else nix_raw("{}")
                continue
        extra.append(d)

    if servers:
        entry.servers = servers
    if extra:
        entry.extraConfig = format_nginx_directives(extra)
    return (name, entry) if entry.configured_fields() else None


def _unique_vhost_key(base: str, existing: dict[str, NginxVirtualHostsEntry]) -> str:
    if base not in existing:
        return base
    suffix = 2
    while f"{base}-{suffix}" in existing:
        suffix += 1
    return f"{base}-{suffix}"


def _expand_glob_paths(context: SystemContext, pattern: str) -> list[str]:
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
                continue
            # Nginx resolves relative include paths against the directory of nginx.conf.
            resolved = (
                posixpath.normpath(raw_target)
                if raw_target.startswith("/")
                else posixpath.normpath(posixpath.join(base_dir, raw_target))
            )
            if skip_include is not None and skip_include(resolved):
                continue
            if not _is_within_base_dir(resolved, base_dir):
                logger.warning("Dropping out-of-tree nginx include: %s", raw_target)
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
    entry_path: str = NGINX_CONF_PATH,
    *,
    base_dir: str = NGINX_CONF_DIR,
    max_depth: int = MAX_INCLUDE_DEPTH,
    skip_include: Callable[[str], bool] | None = None,
) -> list[NginxDirective]:
    """Reads, parses, and expands ``include`` directives confined within ``base_dir``."""
    norm_entry = posixpath.normpath(entry_path)
    norm_base = posixpath.normpath(base_dir)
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


def _load_directives(context: SystemContext) -> list[NginxDirective]:
    if context.is_file(NGINX_CONF_PATH):
        return load_nginx_config(
            context,
            NGINX_CONF_PATH,
            base_dir=NGINX_CONF_DIR,
            skip_include=_should_skip_include,
        )

    # Support drop-in-only fixtures/roots when nginx.conf is absent.
    directives: list[NginxDirective] = []
    http_children: list[NginxDirective] = []
    for directory in FALLBACK_INCLUDE_DIRS:
        if not context.is_dir(directory):
            continue
        for entry in sorted(context.list_directory(directory)):
            if directory.endswith("/conf.d") and not entry.endswith(".conf"):
                continue
            path = posixpath.join(directory, entry)
            if not context.is_file(path):
                continue
            http_children.extend(
                load_nginx_config(
                    context,
                    path,
                    base_dir=NGINX_CONF_DIR,
                    skip_include=_should_skip_include,
                )
            )
    if http_children:
        directives.append(NginxDirective(name="http", children=tuple(http_children)))
    return directives


@nginx.scanner()
def scan(context: SystemContext) -> Nginx | None:
    """Scans nginx systemd state and /etc/nginx configuration."""
    if not context.systemctl.is_enabled(SERVICE_UNIT):
        return None

    mod = Nginx(enable=True)
    directives = _load_directives(context)

    common_http: list[NginxDirective] = []
    upstreams: dict[str, NginxUpstreamsEntry] = {}
    vhosts: dict[str, NginxVirtualHostsEntry] = {}
    worker_rlimit_nofile: int | None = None
    worker_connections: int | None = None

    for d in directives:
        if d.name == "worker_processes" and d.args:
            val = d.args[0]
            if val == "auto":
                mod.workerProcesses = "auto"
            else:
                parsed_wp = parse_int(val, minimum=1)
                if parsed_wp is not None:
                    mod.workerProcesses = parsed_wp
        elif d.name == "user" and d.args:
            user_val = d.args[0]
            if user_val not in STOCK_DISTRO_USERS:
                mod.user = user_val
            if len(d.args) >= 2 and d.args[1] not in STOCK_DISTRO_USERS:
                mod.group = d.args[1]
        elif d.name in ("pid", "daemon", "load_module"):
            continue
        elif d.name == "error_log" and _is_default_log(d.args):
            continue
        elif d.name == "include" and _should_skip_include(d.value):
            continue
        elif d.name == "worker_rlimit_nofile" and d.args:
            parsed_rl = parse_int(d.args[0], minimum=1)
            if parsed_rl is not None:
                worker_rlimit_nofile = parsed_rl
        elif d.name == "events" and d.children:
            mod.eventsConfig = format_nginx_directives(d.children)
            for ed in d.children:
                if ed.name == "worker_connections" and ed.args:
                    parsed_wc = parse_int(ed.args[0], minimum=1)
                    if parsed_wc is not None:
                        worker_connections = parsed_wc
        elif d.name == "stream" and d.children:
            mod.streamConfig = format_nginx_directives(d.children)
        elif d.name == "http" and d.children:
            for hd in d.children:
                if hd.is_block and hd.name == "server":
                    mapped_vh = _map_server(hd)
                    if mapped_vh is not None:
                        key, vh = mapped_vh
                        vhosts[_unique_vhost_key(key, vhosts)] = vh
                elif hd.is_block and hd.name == "upstream":
                    mapped_up = _map_upstream(hd)
                    if mapped_up is not None:
                        up_name, up_entry = mapped_up
                        upstreams[up_name] = up_entry
                elif hd.name == "include" and _should_skip_include(hd.value):
                    continue
                elif (
                    hd.is_block
                    and hd.name == "map"
                    and hd.args == ("$http_upgrade", "$connection_upgrade")
                ):
                    # NixOS already defines this websocket upgrade map in http {}.
                    continue
                elif hd.name == "default_type":
                    # NixOS always emits `default_type application/octet-stream;`.
                    if hd.value != "application/octet-stream":
                        logger.warning(
                            "Dropping conflicting http default_type %r", hd.value
                        )
                    continue
                elif hd.name in ("access_log", "error_log") and _is_default_log(
                    hd.args
                ):
                    continue
                elif hd.name == "client_max_body_size" and hd.args:
                    mod.clientMaxBodySize = hd.args[0]
                elif hd.name == "server_tokens" and hd.args:
                    parsed_st = parse_nginx_bool(hd.args[0])
                    if parsed_st is not None:
                        mod.serverTokens = parsed_st
                    else:
                        # NixOS always emits `server_tokens on/off;`.
                        logger.warning(
                            "Dropping conflicting http server_tokens %r", hd.value
                        )
                elif hd.name == "ssl_protocols" and hd.args:
                    mod.sslProtocols = hd.value
                elif hd.name == "ssl_ciphers" and hd.args:
                    cipher_str = hd.value
                    mod.sslCiphers = (
                        cipher_str.split(":") if ":" in cipher_str else cipher_str
                    )
                elif hd.name in _HTTP_INT_OPTIONS and hd.args:
                    parsed_int = parse_int(hd.args[0], minimum=1)
                    if parsed_int is not None:
                        setattr(mod, _HTTP_INT_OPTIONS[hd.name], parsed_int)
                    else:
                        common_http.append(hd)
                else:
                    common_http.append(hd)

    # NixOS runs gixy on nginx.conf and fails build when worker_connections is set
    # without worker_rlimit_nofile >= 2 * worker_connections.
    if worker_rlimit_nofile is not None:
        mod.appendConfig = f"worker_rlimit_nofile {worker_rlimit_nofile};"
    elif worker_connections is not None:
        mod.appendConfig = f"worker_rlimit_nofile {worker_connections * 2};"

    if common_http:
        mod.commonHttpConfig = format_nginx_directives(common_http)
    if upstreams:
        mod.upstreams = upstreams
    if vhosts:
        mod.virtualHosts = vhosts

    return mod
