"""Scan PCSC-Lite smart card daemon state and configuration.

Checks `pcscd.socket` and `pcscd.service` enablement (Arch/Fedora/Ubuntu),
reads `/etc/default/pcscd` for daemon arguments and reader name filters, and
collects non-empty serial reader configs from `/etc/reader.conf` and
`/etc/reader.conf.d/`. `PCSCLITE_HP_DROPDIR` is omitted because NixOS builds
the driver directory from `services.pcscd.plugins`.
"""

import logging
import posixpath
import shlex

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.pcscd import Pcscd

logger = logging.getLogger(__name__)

pcscd = Scanner("services.pcscd", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["pcscd.socket", "pcscd.service"]
DEFAULT_FILE_PATH = "/etc/default/pcscd"
READER_CONF_FILE = "/etc/reader.conf"
READER_CONF_DIR = "/etc/reader.conf.d"


def _parse_extra_args(raw: str) -> list[str]:
    stripped = raw.strip()
    if not stripped:
        return []
    try:
        return shlex.split(stripped)
    except ValueError as err:
        logger.warning("Ignoring unparseable PCSCD_ARGS value %r: %s", raw, err)
        return []


def _read_reader_config(context: SystemContext, path: str) -> str | None:
    content = context.read_file(path)
    if content is None:
        return None
    has_active_line = any(
        (line := raw.strip()) and not line.startswith("#")
        for raw in content.splitlines()
    )
    if not has_active_line:
        return None
    return content.strip()


def _collect_reader_configs(context: SystemContext) -> list[str]:
    configs: list[str] = []
    if context.is_file(READER_CONF_FILE):
        snippet = _read_reader_config(context, READER_CONF_FILE)
        if snippet:
            configs.append(snippet)

    if context.is_dir(READER_CONF_DIR):
        for path in context.list_files(READER_CONF_DIR):
            name = posixpath.basename(path)
            if name.startswith(".") or name.endswith("~"):
                continue
            snippet = _read_reader_config(context, path)
            if snippet:
                configs.append(snippet)

    return configs


@pcscd.scanner()
def scan(context: SystemContext) -> Pcscd | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    mod = Pcscd(enable=True)

    if context.is_file(DEFAULT_FILE_PATH):
        env = ConfigReader(context, parse_kv, normalize=False).read_config(
            DEFAULT_FILE_PATH
        )

        raw_args = env.get("PCSCD_ARGS")
        if isinstance(raw_args, str):
            extra_args = _parse_extra_args(raw_args)
            if extra_args:
                mod.extraArgs = extra_args

        raw_ignore = env.get("PCSCLITE_FILTER_IGNORE_READER_NAMES")
        if isinstance(raw_ignore, str):
            # NixOS types ignoreReaderNames as listOf (strMatching "[^:]+").
            ignored = [part for part in raw_ignore.split(":") if part]
            if ignored:
                mod.ignoreReaderNames = ignored

        raw_extend = env.get("PCSCLITE_FILTER_EXTEND_READER_NAMES")
        if isinstance(raw_extend, str) and raw_extend:
            mod.extendReaderNames = raw_extend

    reader_configs = _collect_reader_configs(context)
    if reader_configs:
        mod.readerConfigs = reader_configs

    return mod
