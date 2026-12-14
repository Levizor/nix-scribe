"""Scan zram swap configuration from systemd zram-generator or Debian/Ubuntu zram-tools.

Reads shadowed `/etc`, `/usr/local/lib`, and `/usr/lib` `zram-generator.conf{,.d}` files
(Fedora default, optional on Arch/Ubuntu) first, falling back to `zramswap.service` and
`/etc/default/zramswap`. Non-swap zram mount sections are ignored.
"""

import logging
import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.zram import parse_zram_size
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.zram_swap.zram_swap import ZramSwap

logger = logging.getLogger(__name__)

zram_swap = Scanner("zram_swap", phase=ScannerPhase.NORMAL)

ZRAM_GENERATOR_MAIN_PATHS = [
    "/etc/systemd/zram-generator.conf",
    "/usr/local/lib/systemd/zram-generator.conf",
    "/usr/lib/systemd/zram-generator.conf",
]

ZRAM_GENERATOR_DROPIN_DIRS = [
    "/etc/systemd/zram-generator.conf.d",
    "/usr/local/lib/systemd/zram-generator.conf.d",
    "/usr/lib/systemd/zram-generator.conf.d",
]

ZRAMSWAP_DEFAULT_PATH = "/etc/default/zramswap"
ZRAMSWAP_UNIT_NAME = "zramswap.service"

MIB_TO_BYTES = 1024 * 1024
ZRAM_SECTION_RE = re.compile(r"^zram(\d+)$")


def _is_swap_section(section: dict[str, str]) -> bool:
    # systemd-zram-generator defaults [zramN] sections to swap when fs-type and mount-point are unset.
    fs_type = section.get("fs-type", "").strip().lower()
    mount_point = section.get("mount-point", "").strip()
    if fs_type:
        return fs_type == "swap"
    return not mount_point


def _parse_positive_int(raw: str, key: str) -> int | None:
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning("Ignoring invalid integer for %s: %r", key, raw)
        return None
    if value <= 0:
        logger.warning("Ignoring non-positive integer for %s: %r", key, raw)
        return None
    return value


def _is_masked_or_broken(context: SystemContext, path: str) -> bool:
    return context.is_masked(path) or not context.path_exists(path)


def _collect_zram_generator_dropins(context: SystemContext) -> list[str]:
    dropins: dict[str, str | None] = {}
    for dropin_dir in ZRAM_GENERATOR_DROPIN_DIRS:
        for name in context.list_directory(dropin_dir):
            if not name.endswith(".conf") or name in dropins:
                continue
            path = f"{dropin_dir}/{name}"
            if not (context.is_symlink(path) or context.path_exists(path)):
                continue
            dropins[name] = None if _is_masked_or_broken(context, path) else path

    return [path for _, path in sorted(dropins.items()) if path is not None]


def _scan_zram_generator(context: SystemContext) -> ZramSwap | None:
    active_paths: list[str] = []
    for main_path in ZRAM_GENERATOR_MAIN_PATHS:
        if context.is_symlink(main_path) or context.path_exists(main_path):
            if not _is_masked_or_broken(context, main_path):
                active_paths.append(main_path)
            break
    active_paths.extend(_collect_zram_generator_dropins(context))

    reader = ConfigReader(context, parse_ini, normalize=False)
    config = reader.read_merge_configs_from_paths_list(active_paths)

    swap_sections: list[tuple[int, dict[str, str]]] = []
    for name, section in config.items():
        match = ZRAM_SECTION_RE.match(name)
        if not match or not isinstance(section, dict):
            continue
        if _is_swap_section(section):
            swap_sections.append((int(match.group(1)), section))

    if not swap_sections:
        return None

    swap_sections.sort(key=lambda item: item[0])
    primary = swap_sections[0][1]

    mod = ZramSwap(enable=True)
    if len(swap_sections) > 1:
        mod.swapDevices = len(swap_sections)

    if "zram-size" in primary:
        parsed_size = parse_zram_size(primary["zram-size"])
        if parsed_size is None:
            logger.warning(
                "Ignoring unsupported zram-size expression: %r", primary["zram-size"]
            )
        else:
            if parsed_size.ram_fraction is not None:
                percent = round(parsed_size.ram_fraction * 100)
                if percent > 0:
                    mod.memoryPercent = percent
            if parsed_size.max_mib is not None:
                max_bytes = round(parsed_size.max_mib * MIB_TO_BYTES)
                if max_bytes > 0:
                    mod.memoryMax = max_bytes
    else:
        if "zram-fraction" in primary:
            try:
                fraction = float(primary["zram-fraction"].strip())
                percent = round(fraction * 100)
                if percent > 0:
                    mod.memoryPercent = percent
            except ValueError:
                logger.warning(
                    "Ignoring invalid zram-fraction: %r", primary["zram-fraction"]
                )
        if "max-zram-size" in primary:
            raw_max = primary["max-zram-size"].strip()
            if raw_max.lower() != "none":
                max_mib = _parse_positive_int(raw_max, "max-zram-size")
                if max_mib is not None:
                    mod.memoryMax = max_mib * MIB_TO_BYTES

    if "compression-algorithm" in primary:
        algo = primary["compression-algorithm"].strip()
        if algo:
            mod.algorithm = algo

    if "swap-priority" in primary:
        try:
            mod.priority = int(primary["swap-priority"].strip())
        except ValueError:
            logger.warning(
                "Ignoring invalid swap-priority: %r", primary["swap-priority"]
            )

    if "writeback-device" in primary:
        device = primary["writeback-device"].strip()
        if device.startswith("/"):
            # NixOS zramSwap asserts swapDevices <= 1 when writebackDevice is set.
            if len(swap_sections) <= 1:
                mod.writebackDevice = device
            else:
                logger.warning(
                    "Ignoring writeback-device %r because multiple zram swap devices are configured",
                    device,
                )
        elif device:
            logger.warning("Ignoring non-absolute writeback-device: %r", device)

    return mod


def _scan_zram_tools(context: SystemContext) -> ZramSwap | None:
    if not context.systemctl.is_enabled(ZRAMSWAP_UNIT_NAME):
        return None

    mod = ZramSwap(enable=True)
    if not context.path_exists(ZRAMSWAP_DEFAULT_PATH):
        return mod

    reader = ConfigReader(context, parse_kv, normalize=False)
    config = reader.read_config(ZRAMSWAP_DEFAULT_PATH)

    if "ALGO" in config:
        algo = str(config["ALGO"]).strip()
        if algo:
            mod.algorithm = algo

    if "PERCENT" in config:
        percent = _parse_positive_int(str(config["PERCENT"]), "PERCENT")
        if percent is not None:
            mod.memoryPercent = percent
    elif "SIZE" in config:
        size_mib = _parse_positive_int(str(config["SIZE"]), "SIZE")
        if size_mib is not None:
            mod.memoryMax = size_mib * MIB_TO_BYTES

    if "PRIORITY" in config:
        try:
            mod.priority = int(str(config["PRIORITY"]).strip())
        except ValueError:
            logger.warning("Ignoring invalid PRIORITY: %r", config["PRIORITY"])

    return mod


@zram_swap.scanner()
def scan(context: SystemContext) -> ZramSwap | None:
    mod = _scan_zram_generator(context)
    if mod is not None:
        return mod
    return _scan_zram_tools(context)
