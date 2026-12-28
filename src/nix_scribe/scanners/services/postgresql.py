"""Scan PostgreSQL configuration across Debian/Ubuntu, Fedora, and Arch.

Checks `postgresql.service` and `postgresql@.service` instances (Debian/Ubuntu
clusters), expands `include`/`include_if_exists`/`include_dir` directives, and
applies `postgresql.auto.conf` overrides last. Drops distro-managed filesystem
paths and NixOS-owned keys (`listen_addresses`, `jit`, `log_destination`,
`hba_file`, `ident_file`, `data_directory`).
"""

import posixpath
from typing import Any

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.postgresql import (
    parse_pg_hba_include,
    parse_pg_hba_lines,
    parse_postgresql_config,
)
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.postgresql import Postgresql

postgresql = Scanner("services.postgresql", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["postgresql.service"]
TEMPLATE_UNIT = "postgresql@.service"

DEBIAN_ETC_DIR = "/etc/postgresql"
DEBIAN_SHARE_DIR = "/usr/share/postgresql"
DEBIAN_LIB_DIR = "/usr/lib/postgresql"
FEDORA_PGSQL_DIR = "/var/lib/pgsql"
FEDORA_DATA_DIR = "/var/lib/pgsql/data"
FEDORA_SHARE_EXT_DIR = "/usr/share/pgsql/extension"
FEDORA_LIB_DIRS = ("/usr/lib64/pgsql", "/usr/lib/pgsql")
ARCH_DATA_DIR = "/var/lib/postgres/data"
ARCH_SHARE_EXT_DIR = "/usr/share/postgresql/extension"
ARCH_LIB_DIR = "/usr/lib/postgresql"
PGDG_PREFIX = "pgsql-"

SNAKEOIL_SSL_CERT = "/etc/ssl/certs/ssl-cert-snakeoil.pem"
SNAKEOIL_SSL_KEY = "/etc/ssl/private/ssl-cert-snakeoil.key"

MAX_INCLUDE_DEPTH = 10
LOCAL_LISTEN_ADDRESSES = frozenset({"localhost", "127.0.0.1", "::1"})

# Maps .control stems to non-broken, free attrs in pkgs.postgresql.pkgs.
# Built-in contrib extensions (pg_stat_statements, pg_trgm, uuid-ossp, etc.) are omitted.
EXTENSION_CONTROL_MAP: dict[str, str] = {
    "address_standardizer": "postgis",
    "address_standardizer_data_us": "postgis",
    "age": "age",
    "anon": "anonymizer",
    "byteamagic": "pg_byteamagic",
    "citus": "citus",
    "datasketches": "apache_datasketches",
    "ddlx": "pgddl",
    "h3": "h3-pg",
    "h3_postgis": "h3-pg",
    "hll": "pg_hll",
    "http": "pgsql-http",
    "hypopg": "hypopg",
    "ip4r": "ip4r",
    "ogr_fdw": "ogr_fdw",
    "periods": "periods",
    "pg_background": "pg_background",
    "pg_bigm": "pg_bigm",
    "pg_cron": "pg_cron",
    "pg_csv": "pg_csv",
    "pg_duckdb": "pg_duckdb",
    "pg_graphql": "pg_graphql",
    "pg_hint_plan": "pg_hint_plan",
    "pg_ivm": "pg_ivm",
    "pg_jsonschema": "pg_jsonschema",
    "pg_libversion": "pg_libversion",
    "pg_net": "pg_net",
    "pg_partman": "pg_partman",
    "pg_rational": "pg_rational",
    "pg_relusage": "pg_relusage",
    "pg_repack": "pg_repack",
    "pg_search": "pg_search",
    "pg_similarity": "pg_similarity",
    "pg_squeeze": "pg_squeeze",
    "pg_textsearch": "pg_textsearch",
    "pg_tle": "pg_tle",
    "pg_uuidv7": "pg_uuidv7",
    "pg_when": "pg_when",
    "pgactive": "pgactive",
    "pgaudit": "pgaudit",
    "pgjwt": "pgjwt",
    "pgmq": "pgmq",
    "pgroonga": "pgroonga",
    "pgrouting": "pgrouting",
    "pgsodium": "pgsodium",
    "pgtap": "pgtap",
    "pgx_ulid": "pgx_ulid",
    "plperl": "plperl",
    "plperlu": "plperl",
    "plpgsql_check": "plpgsql_check",
    "plpython3u": "plpython3",
    "plr": "plr",
    "pltcl": "pltcl",
    "pltclu": "pltcl",
    "pointcloud": "pointcloud",
    "pointcloud_postgis": "pointcloud",
    "postgis": "postgis",
    "postgis_raster": "postgis",
    "postgis_sfcgal": "postgis",
    "postgis_tiger_geocoder": "postgis",
    "postgis_topology": "postgis",
    "roaringbitmap": "pg_roaringbitmap",
    "rum": "rum",
    "semver": "pg-semver",
    "system_stats": "system_stats",
    "tds_fdw": "tds_fdw",
    "temporal_tables": "temporal_tables",
    # Upstream timescaledb is unfree; default to the Apache-2.0 build.
    "timescaledb": "timescaledb-apache",
    "tin": "lead",
    "topn": "pg_topn",
    "vchord": "vectorchord",
    "vector": "pgvector",
    "vectorscale": "pgvectorscale",
}

# Maps shared_preload_libraries / .so stems (including preload-only modules without .control files).
EXTENSION_LIB_MAP: dict[str, str] = {
    **EXTENSION_CONTROL_MAP,
    "pg_partman_bgw": "pg_partman",
    "repmgr": "repmgr",
    "safeupdate": "pg_safeupdate",
    "wal2json": "wal2json",
}

# Distro plumbing or keys managed directly by NixOS services.postgresql.
OMITTED_SETTINGS = frozenset(
    {
        "data_directory",
        "hba_file",
        "ident_file",
        "external_pid_file",
        "unix_socket_directories",
        "stats_temp_directory",
        "cluster_name",
        "include",
        "include_if_exists",
        "include_dir",
        "listen_addresses",
        "jit",
        "log_destination",
        # NixOS runs postgresql-configfile-check in a build sandbox without host locales,
        # so initdb-emitted lc_* values fail validation when written to postgresql.conf.
        "lc_messages",
        "lc_monetary",
        "lc_numeric",
        "lc_time",
    }
)


def _version_sort_key(name: str) -> tuple[int, tuple[int, ...], str]:
    parts = name.split(".")
    if all(part.isdigit() for part in parts):
        return (1, tuple(int(part) for part in parts), name)
    return (0, (), name)


def _enabled_pgdg_versions(context: SystemContext) -> list[str]:
    versions: list[str] = []
    for entry in sorted(
        context.list_directory(FEDORA_PGSQL_DIR),
        key=_version_sort_key,
        reverse=True,
    ):
        if entry == "data":
            continue
        if all(part.isdigit() for part in entry.split(".")):
            if context.systemctl.is_enabled(f"postgresql-{entry}.service"):
                versions.append(entry)
    return versions


def _discover_config_dir(
    context: SystemContext,
    enabled_instances: list[str],
    enabled_pgdg: list[str],
) -> str | None:
    # Prefer the cluster directory backing an enabled Debian/Ubuntu template instance.
    for instance in enabled_instances:
        body = instance.removeprefix("postgresql@").removesuffix(".service")
        if "-" in body:
            ver, cluster = body.split("-", 1)
            candidate = posixpath.join(DEBIAN_ETC_DIR, ver, cluster)
            if context.is_file(posixpath.join(candidate, "postgresql.conf")):
                return candidate

    # Prefer the data directory backing an enabled Fedora/RHEL PGDG versioned unit.
    for ver in enabled_pgdg:
        candidate = posixpath.join(FEDORA_PGSQL_DIR, ver, "data")
        if context.is_file(posixpath.join(candidate, "postgresql.conf")):
            return candidate

    versions = sorted(
        context.list_directory(DEBIAN_ETC_DIR), key=_version_sort_key, reverse=True
    )
    for ver in versions:
        ver_dir = posixpath.join(DEBIAN_ETC_DIR, ver)
        clusters = sorted(
            context.list_directory(ver_dir),
            key=lambda c: (c != "main", c),
        )
        for cluster in clusters:
            candidate = posixpath.join(ver_dir, cluster)
            if context.is_file(posixpath.join(candidate, "postgresql.conf")):
                return candidate

    pgdg_versions = sorted(
        context.list_directory(FEDORA_PGSQL_DIR), key=_version_sort_key, reverse=True
    )
    for ver in pgdg_versions:
        if ver == "data":
            continue
        candidate = posixpath.join(FEDORA_PGSQL_DIR, ver, "data")
        if context.is_file(posixpath.join(candidate, "postgresql.conf")):
            return candidate

    for candidate in (FEDORA_DATA_DIR, ARCH_DATA_DIR):
        if context.is_file(posixpath.join(candidate, "postgresql.conf")):
            return candidate

    return None


def _resolve_relative(base_file: str, target: str) -> str:
    if posixpath.isabs(target):
        return posixpath.normpath(target)
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_file), target))


def _resolve_auth_path(
    override: Any,
    *,
    config_dir: str,
    data_dir: str | None,
    default_name: str,
) -> str:
    if isinstance(override, str) and override:
        if posixpath.isabs(override):
            return posixpath.normpath(override)
        # PostgreSQL resolves relative hba_file/ident_file paths against data_directory.
        base_dir = data_dir if data_dir is not None else config_dir
        return posixpath.normpath(posixpath.join(base_dir, override))
    return posixpath.join(config_dir, default_name)


def _load_conf_file(
    context: SystemContext,
    reader: ConfigReader,
    path: str,
    seen: set[str],
    depth: int,
) -> dict[str, Any]:
    norm_path = posixpath.normpath(path)
    if depth > MAX_INCLUDE_DEPTH or norm_path in seen or not context.is_file(norm_path):
        return {}

    seen.add(norm_path)
    settings: dict[str, Any] = {}
    try:
        for entry in reader.read_config(norm_path).get("entries", []):
            kind = entry["kind"]
            key = entry["key"]
            value = entry["value"]
            if kind == "setting":
                settings[key] = value
            elif kind in ("include", "include_if_exists"):
                inc_path = _resolve_relative(norm_path, str(value))
                settings.update(
                    _load_conf_file(context, reader, inc_path, seen, depth + 1)
                )
            elif kind == "include_dir":
                inc_dir = _resolve_relative(norm_path, str(value))
                for file_path in context.list_files(inc_dir, suffix=".conf"):
                    # PostgreSQL ignores dotfiles inside include_dir.
                    if posixpath.basename(file_path).startswith("."):
                        continue
                    settings.update(
                        _load_conf_file(context, reader, file_path, seen, depth + 1)
                    )
    finally:
        seen.discard(norm_path)
    return settings


def _enables_tcpip(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    for addr in value.split(","):
        host = addr.strip().lower()
        if host and host not in LOCAL_LISTEN_ADDRESSES:
            return True
    return False


def _load_auth_lines(
    context: SystemContext,
    reader: ConfigReader,
    path: str,
    seen: set[str],
    depth: int,
) -> list[str]:
    norm_path = posixpath.normpath(path)
    if depth > MAX_INCLUDE_DEPTH or norm_path in seen or not context.is_file(norm_path):
        return []

    seen.add(norm_path)
    lines: list[str] = []
    try:
        for line in reader.read_config(norm_path).get("lines", []):
            include = parse_pg_hba_include(line)
            if include is None:
                lines.append(line)
                continue
            kind, target = include
            if kind in ("include", "include_if_exists"):
                inc_path = _resolve_relative(norm_path, target)
                lines.extend(
                    _load_auth_lines(context, reader, inc_path, seen, depth + 1)
                )
            elif kind == "include_dir":
                inc_dir = _resolve_relative(norm_path, target)
                for file_path in context.list_files(inc_dir, suffix=".conf"):
                    if posixpath.basename(file_path).startswith("."):
                        continue
                    lines.extend(
                        _load_auth_lines(context, reader, file_path, seen, depth + 1)
                    )
    finally:
        seen.discard(norm_path)
    return lines


def _detect_major_version(
    context: SystemContext, config_dir: str, data_dir: str | None
) -> str | None:
    if config_dir.startswith(f"{DEBIAN_ETC_DIR}/"):
        rel = config_dir.removeprefix(f"{DEBIAN_ETC_DIR}/")
        first = rel.split("/", 1)[0]
        if first and all(part.isdigit() for part in first.split(".")):
            return first.split(".", 1)[0]
    if config_dir.startswith(f"{FEDORA_PGSQL_DIR}/"):
        rel = config_dir.removeprefix(f"{FEDORA_PGSQL_DIR}/")
        first = rel.split("/", 1)[0]
        if (
            first
            and first != "data"
            and all(part.isdigit() for part in first.split("."))
        ):
            return first.split(".", 1)[0]

    for candidate_dir in (data_dir, config_dir):
        if not candidate_dir:
            continue
        pg_version_path = posixpath.join(candidate_dir, "PG_VERSION")
        if context.is_file(pg_version_path):
            content = context.read_file(pg_version_path)
            if content:
                ver = content.strip().split(".", 1)[0]
                if ver.isdigit():
                    return ver
    return None


def _pgdg_dirs(context: SystemContext, suffix: str) -> list[str]:
    dirs: list[str] = []
    for entry in context.list_directory("/usr"):
        if entry.startswith(PGDG_PREFIX) and entry.removeprefix(PGDG_PREFIX).isdigit():
            candidate = posixpath.join("/usr", entry, suffix)
            if context.is_dir(candidate):
                dirs.append(candidate)
    return dirs


def _discover_extension_dirs(
    context: SystemContext, major_version: str | None
) -> list[str]:
    candidates: list[str] = []
    if major_version is not None:
        candidates.extend(
            [
                posixpath.join(DEBIAN_SHARE_DIR, major_version, "extension"),
                posixpath.join(
                    "/usr", f"{PGDG_PREFIX}{major_version}", "share", "extension"
                ),
                ARCH_SHARE_EXT_DIR,
                FEDORA_SHARE_EXT_DIR,
            ]
        )
    else:
        candidates.extend([ARCH_SHARE_EXT_DIR, FEDORA_SHARE_EXT_DIR])
        for entry in context.list_directory(DEBIAN_SHARE_DIR):
            if entry.isdigit():
                candidates.append(posixpath.join(DEBIAN_SHARE_DIR, entry, "extension"))
        candidates.extend(_pgdg_dirs(context, "share/extension"))
    return [d for d in dict.fromkeys(candidates) if context.is_dir(d)]


def _discover_lib_dirs(context: SystemContext, major_version: str | None) -> list[str]:
    candidates: list[str] = []
    if major_version is not None:
        candidates.extend(
            [
                posixpath.join(DEBIAN_LIB_DIR, major_version, "lib"),
                posixpath.join("/usr", f"{PGDG_PREFIX}{major_version}", "lib"),
                ARCH_LIB_DIR,
                *FEDORA_LIB_DIRS,
            ]
        )
    else:
        candidates.extend([ARCH_LIB_DIR, *FEDORA_LIB_DIRS])
        for entry in context.list_directory(DEBIAN_LIB_DIR):
            if entry.isdigit():
                candidates.append(posixpath.join(DEBIAN_LIB_DIR, entry, "lib"))
        candidates.extend(_pgdg_dirs(context, "lib"))
    return [d for d in dict.fromkeys(candidates) if context.is_dir(d)]


def _detect_extensions(
    context: SystemContext,
    *,
    config_dir: str,
    data_dir: str | None,
    raw_settings: dict[str, Any],
) -> list[str]:
    major_version = _detect_major_version(context, config_dir, data_dir)
    found: set[str] = set()

    for ext_dir in _discover_extension_dirs(context, major_version):
        for filename in context.list_files(
            ext_dir, suffix=".control", full_paths=False
        ):
            stem = filename.removesuffix(".control")
            attr = EXTENSION_CONTROL_MAP.get(stem)
            if attr is not None:
                found.add(attr)

    for lib_dir in _discover_lib_dirs(context, major_version):
        for filename in context.list_files(lib_dir, suffix=".so", full_paths=False):
            stem = filename.removesuffix(".so")
            attr = EXTENSION_LIB_MAP.get(stem)
            if attr is not None:
                found.add(attr)

    preload_raw = raw_settings.get("shared_preload_libraries")
    if isinstance(preload_raw, str):
        for entry in preload_raw.split(","):
            name = posixpath.basename(entry.strip()).removesuffix(".so")
            attr = EXTENSION_LIB_MAP.get(name)
            if attr is not None:
                found.add(attr)

    return sorted(found)


@postgresql.scanner()
def scan(context: SystemContext) -> Postgresql | None:
    enabled_instances = context.systemctl.enabled_instances(TEMPLATE_UNIT)
    enabled_pgdg = _enabled_pgdg_versions(context)
    is_enabled = (
        bool(enabled_instances)
        or bool(enabled_pgdg)
        or any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES)
    )
    if not is_enabled:
        return None

    mod = Postgresql(enable=True)
    config_dir = _discover_config_dir(context, enabled_instances, enabled_pgdg)
    if config_dir is None:
        return mod

    reader = ConfigReader(context, parse_postgresql_config, normalize=False)
    main_conf = posixpath.join(config_dir, "postgresql.conf")
    raw_settings = _load_conf_file(context, reader, main_conf, set(), 0)

    # ALTER SYSTEM writes overrides into postgresql.auto.conf inside data_directory only.
    raw_data_dir = raw_settings.get("data_directory")
    data_dir = (
        posixpath.normpath(raw_data_dir)
        if isinstance(raw_data_dir, str) and posixpath.isabs(raw_data_dir)
        else None
    )
    auto_dir = data_dir if data_dir is not None else config_dir
    auto_conf = posixpath.join(auto_dir, "postgresql.auto.conf")
    if context.is_file(auto_conf):
        raw_settings.update(_load_conf_file(context, reader, auto_conf, set(), 0))
        # Re-read data_directory if postgresql.auto.conf altered it.
        raw_data_dir = raw_settings.get("data_directory")
        data_dir = (
            posixpath.normpath(raw_data_dir)
            if isinstance(raw_data_dir, str) and posixpath.isabs(raw_data_dir)
            else None
        )

    if "listen_addresses" in raw_settings:
        mod.enableTCPIP = _enables_tcpip(raw_settings["listen_addresses"])

    if "jit" in raw_settings:
        jit_enabled = parse_bool(raw_settings["jit"])
        if jit_enabled is not None:
            mod.enableJIT = jit_enabled

    settings: dict[str, Any] = {}
    for key, value in raw_settings.items():
        if key in OMITTED_SETTINGS:
            continue
        if key == "port":
            port = parse_int(value, minimum=0, maximum=65535)
            if port is not None:
                settings[key] = port
        elif key == "shared_preload_libraries":
            if isinstance(value, str):
                libs = [item.strip() for item in value.split(",") if item.strip()]
                if libs:
                    settings[key] = libs
        else:
            settings[key] = value

    # Drop Debian/Ubuntu stock snakeoil cert paths so NixOS doesn't reference missing files.
    has_snakeoil_cert = raw_settings.get("ssl_cert_file") == SNAKEOIL_SSL_CERT
    has_snakeoil_key = raw_settings.get("ssl_key_file") == SNAKEOIL_SSL_KEY
    if has_snakeoil_cert:
        settings.pop("ssl_cert_file", None)
    if has_snakeoil_key:
        settings.pop("ssl_key_file", None)
    if (
        (has_snakeoil_cert or has_snakeoil_key)
        and parse_bool(settings.get("ssl")) is True
        and "ssl_cert_file" not in settings
        and "ssl_key_file" not in settings
    ):
        settings.pop("ssl", None)

    if settings:
        mod.settings = settings

    auth_reader = ConfigReader(context, parse_pg_hba_lines, normalize=False)
    hba_path = _resolve_auth_path(
        raw_settings.get("hba_file"),
        config_dir=config_dir,
        data_dir=data_dir,
        default_name="pg_hba.conf",
    )
    hba_lines = _load_auth_lines(context, auth_reader, hba_path, set(), 0)
    if hba_lines:
        mod.authentication = "\n".join(hba_lines)

    ident_path = _resolve_auth_path(
        raw_settings.get("ident_file"),
        config_dir=config_dir,
        data_dir=data_dir,
        default_name="pg_ident.conf",
    )
    ident_lines = _load_auth_lines(context, auth_reader, ident_path, set(), 0)
    if ident_lines:
        mod.identMap = "\n".join(ident_lines)

    extensions = _detect_extensions(
        context,
        config_dir=config_dir,
        data_dir=data_dir,
        raw_settings=raw_settings,
    )
    if extensions:
        mod.extensions = nix_raw(f"ps: with ps; [ {' '.join(extensions)} ]")
        mod.claim(*(f"postgresqlPackages.{ext}" for ext in extensions))

    return mod
