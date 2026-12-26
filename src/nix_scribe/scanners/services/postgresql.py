"""Scan PostgreSQL configuration across Debian/Ubuntu, Fedora, and Arch.

Checks `postgresql.service` and `postgresql@.service` instances (Debian/Ubuntu
clusters), expands `include`/`include_if_exists`/`include_dir` directives, and
applies `postgresql.auto.conf` overrides last. Drops distro-managed filesystem
paths and NixOS-owned keys (`listen_addresses`, `jit`, `log_destination`,
`hba_file`, `ident_file`, `data_directory`).
"""

import posixpath
from typing import Any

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
FEDORA_PGSQL_DIR = "/var/lib/pgsql"
FEDORA_DATA_DIR = "/var/lib/pgsql/data"
ARCH_DATA_DIR = "/var/lib/postgres/data"

SNAKEOIL_SSL_CERT = "/etc/ssl/certs/ssl-cert-snakeoil.pem"
SNAKEOIL_SSL_KEY = "/etc/ssl/private/ssl-cert-snakeoil.key"

MAX_INCLUDE_DEPTH = 10
LOCAL_LISTEN_ADDRESSES = frozenset({"localhost", "127.0.0.1", "::1"})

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

    return mod
