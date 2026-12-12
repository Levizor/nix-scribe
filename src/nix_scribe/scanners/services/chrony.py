import fnmatch
import logging
import os
import shlex
from collections import Counter
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.chrony import parse_chrony_config, parse_chrony_sources
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.chrony import Chrony

logger = logging.getLogger(__name__)

chrony = Scanner("services.chrony", phase=ScannerPhase.NORMAL)

UNIT_NAMES = [
    "chronyd.service",
    "chrony.service",
    "chronyd-restricted.service",
]

MAIN_CONFIG_PATHS = [
    "/etc/chrony.conf",
    "/etc/chrony/chrony.conf",
]

DEFAULT_CONF_DIRS = [
    "/etc/chrony/conf.d",
]

DEFAULT_SOURCE_DIRS = [
    "/etc/chrony/sources.d",
]

ENV_CONFIG_PATHS = [
    "/etc/default/chrony",
    "/etc/sysconfig/chronyd",
]

DEFAULT_STATE_DIR = "/var/lib/chrony"
DEFAULT_AUTOTRIM_THRESHOLD = 30
DEFAULT_INITSTEPSLEW_THRESHOLD = 1000

SIMPLE_SERVER_OPTIONS = frozenset({"iburst", "offline", "nts"})
OMITTED_DIRECTIVES = frozenset(
    {
        "confdir",
        "sourcedir",
        "include",
        "driftfile",
        "keyfile",
        "rtcfile",
        "rtcautotrim",
        "rtconutc",
        "user",
        "pidfile",
    }
)
SKIPPED_FLAGS_NO_ARG = frozenset({"-n", "-d", "-m", "-q", "-Q"})
SKIPPED_FLAGS_WITH_ARG = frozenset({"-u", "-f", "-F"})


def _is_runtime_path(path: str) -> bool:
    normalized = os.path.normpath(path)
    return normalized == "/run" or normalized.startswith("/run/")


def _read_include_pattern(
    context: SystemContext,
    pattern: str,
    reader: ConfigReader,
    seen_files: set[str],
) -> list[dict[str, Any]]:
    if _is_runtime_path(pattern):
        return []

    has_glob = any(ch in pattern for ch in ("*", "?", "["))
    if not has_glob:
        normalized = os.path.normpath(pattern)
        if normalized in seen_files or not context.path_exists(normalized):
            return []
        seen_files.add(normalized)
        return reader.read_config(normalized).get("directives", [])

    parent = os.path.dirname(pattern)
    basename_pattern = os.path.basename(pattern)
    if not parent or not context.path_exists(parent):
        return []

    directives: list[dict[str, Any]] = []
    for entry in context.list_directory(parent):
        if not fnmatch.fnmatch(entry, basename_pattern):
            continue
        file_path = os.path.normpath(os.path.join(parent, entry))
        if file_path in seen_files or not context.path_exists(file_path):
            continue
        if os.path.isdir(context.resolve_path(file_path)):
            continue
        seen_files.add(file_path)
        directives.extend(reader.read_config(file_path).get("directives", []))
    return directives


def _collect_directives(context: SystemContext) -> list[dict[str, Any]]:
    main_reader = ConfigReader(context, parse_chrony_config, normalize=False)
    conf_reader = ConfigReader(
        context, parse_chrony_config, normalize=False, suffix=".conf"
    )
    source_reader = ConfigReader(
        context, parse_chrony_sources, normalize=False, suffix=".sources"
    )

    seen_files: set[str] = set()
    seen_conf_dirs: set[str] = set()
    seen_source_dirs: set[str] = set()

    existing_main = [p for p in MAIN_CONFIG_PATHS if context.path_exists(p)]
    for path in existing_main:
        seen_files.add(os.path.normpath(path))

    main_directives: list[dict[str, Any]] = (
        main_reader.read_merge_configs_from_paths_list(existing_main).get(
            "directives", []
        )
    )

    all_directives: list[dict[str, Any]] = []
    for directive in main_directives:
        name = directive["name"]
        args = directive["args"]

        if name == "confdir":
            for directory in args:
                norm_dir = os.path.normpath(directory)
                if (
                    _is_runtime_path(norm_dir)
                    or norm_dir in seen_conf_dirs
                    or not context.path_exists(norm_dir)
                ):
                    continue
                seen_conf_dirs.add(norm_dir)
                all_directives.extend(
                    conf_reader.read_config(norm_dir).get("directives", [])
                )
        elif name == "sourcedir":
            for directory in args:
                norm_dir = os.path.normpath(directory)
                if (
                    _is_runtime_path(norm_dir)
                    or norm_dir in seen_source_dirs
                    or not context.path_exists(norm_dir)
                ):
                    continue
                seen_source_dirs.add(norm_dir)
                all_directives.extend(
                    source_reader.read_config(norm_dir).get("directives", [])
                )
        elif name == "include" and args:
            all_directives.extend(
                _read_include_pattern(context, args[0], main_reader, seen_files)
            )
        else:
            all_directives.append(directive)

    for conf_dir in DEFAULT_CONF_DIRS:
        norm_dir = os.path.normpath(conf_dir)
        if norm_dir not in seen_conf_dirs and context.path_exists(norm_dir):
            seen_conf_dirs.add(norm_dir)
            all_directives.extend(
                conf_reader.read_config(norm_dir).get("directives", [])
            )

    for source_dir in DEFAULT_SOURCE_DIRS:
        norm_dir = os.path.normpath(source_dir)
        if norm_dir not in seen_source_dirs and context.path_exists(norm_dir):
            seen_source_dirs.add(norm_dir)
            all_directives.extend(
                source_reader.read_config(norm_dir).get("directives", [])
            )

    return all_directives


def _parse_number(raw: str) -> int | float | None:
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        value = float(raw)
        return int(value) if value.is_integer() else value
    except ValueError:
        return None


def _parse_extra_flags(context: SystemContext) -> list[str]:
    env_reader = ConfigReader(context, parse_kv, normalize=False)
    env_data = env_reader.read_merge_configs_from_paths_list(ENV_CONFIG_PATHS)

    raw_opts = env_data.get("DAEMON_OPTS") or env_data.get("OPTIONS")
    if not isinstance(raw_opts, str) or not raw_opts.strip():
        return []

    try:
        tokens = shlex.split(raw_opts)
    except ValueError:
        logger.warning("Failed to tokenize chrony daemon flags: %r", raw_opts)
        return []

    flags: list[str] = []
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        if token in SKIPPED_FLAGS_NO_ARG:
            idx += 1
            continue
        if token in SKIPPED_FLAGS_WITH_ARG:
            idx += 2
            continue
        if any(
            token.startswith(prefix) and len(token) > len(prefix)
            for prefix in SKIPPED_FLAGS_WITH_ARG
        ):
            idx += 1
            continue
        flags.append(token)
        idx += 1

    return flags


@chrony.scanner()
def scan(context: SystemContext) -> Chrony | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    directives = _collect_directives(context)

    simple_servers: list[tuple[str, str, bool, str]] = []
    extra_lines: list[str] = []
    has_rtcsync = False
    autotrim_threshold: int | None = None
    state_dir: str | None = None
    initstepslew_threshold: int | float | None = None
    initstepslew_raw: str | None = None
    ntsdumpdir_entries: list[tuple[str, str]] = []

    for directive in directives:
        name = directive["name"]
        args = directive["args"]
        raw = directive["raw"]

        if name == "server" and args:
            host = args[0]
            opt_tokens = [token.lower() for token in args[1:]]
            opt_set = set(opt_tokens)
            if opt_set <= SIMPLE_SERVER_OPTIONS and not (
                "iburst" in opt_set and "offline" in opt_set
            ):
                mode = "offline" if "offline" in opt_set else "iburst"
                use_nts = "nts" in opt_set
                simple_servers.append((host, mode, use_nts, raw))
            else:
                extra_lines.append(raw)
        elif name == "driftfile" and args:
            parent = os.path.dirname(args[0])
            if parent:
                state_dir = parent
        elif name == "rtcsync":
            has_rtcsync = True
            extra_lines.append(raw)
        elif name == "rtcautotrim" and args:
            parsed = _parse_number(args[0])
            if isinstance(parsed, int) and parsed > 0:
                autotrim_threshold = parsed
        elif name == "initstepslew" and args:
            parsed = _parse_number(args[0])
            if parsed is not None:
                initstepslew_threshold = parsed
                initstepslew_raw = raw
            else:
                extra_lines.append(raw)
        elif name == "ntsdumpdir" and args:
            ntsdumpdir_entries.append((args[0], raw))
        elif name in OMITTED_DIRECTIVES:
            continue
        else:
            extra_lines.append(raw)

    mod = Chrony(enable=True)

    effective_state_dir = state_dir or DEFAULT_STATE_DIR
    if state_dir and state_dir != DEFAULT_STATE_DIR:
        mod.directory = state_dir

    use_nts_global = False
    if simple_servers:
        counts = Counter((mode, use_nts) for _, mode, use_nts, _ in simple_servers)
        chosen_mode, chosen_nts = max(
            counts.items(),
            key=lambda item: (item[1], item[0] == ("iburst", False)),
        )[0]

        mapped_servers: list[str] = []
        for host, mode, use_nts, raw in simple_servers:
            if (mode, use_nts) == (chosen_mode, chosen_nts):
                if host not in mapped_servers:
                    mapped_servers.append(host)
            else:
                extra_lines.append(raw)

        if mapped_servers:
            mod.servers = mapped_servers
        if chosen_mode != "iburst":
            mod.serverOption = chosen_mode
        if chosen_nts:
            mod.enableNTS = True
            use_nts_global = True

    if not use_nts_global:
        for dump_dir, raw in ntsdumpdir_entries:
            if os.path.normpath(dump_dir) != os.path.normpath(effective_state_dir):
                extra_lines.append(raw)

    if has_rtcsync:
        mod.enableRTCTrimming = False
    elif (
        autotrim_threshold is not None
        and autotrim_threshold != DEFAULT_AUTOTRIM_THRESHOLD
    ):
        mod.autotrimThreshold = autotrim_threshold

    if initstepslew_threshold is not None:
        if mod.servers:
            mod.initstepslew_enabled = True
            if initstepslew_threshold != DEFAULT_INITSTEPSLEW_THRESHOLD:
                mod.initstepslew_threshold = initstepslew_threshold
        elif initstepslew_raw is not None:
            extra_lines.append(initstepslew_raw)

    if extra_lines:
        mod.extraConfig = "\n".join(extra_lines)

    extra_flags = _parse_extra_flags(context)
    if extra_flags:
        mod.extraFlags = extra_flags

    return mod
