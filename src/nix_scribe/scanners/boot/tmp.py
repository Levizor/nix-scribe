import configparser
import logging
import os
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.fstab import parse_fstab, parse_mount_options
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.tmpfiles import parse_tmpfiles
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.boot.tmp import Tmp

logger = logging.getLogger(__name__)

boot_tmp = Scanner("boot.tmp", phase=ScannerPhase.NORMAL)

SYSTEMD_SYSTEM_DIRS = [
    "/etc/systemd/system",
    "/usr/lib/systemd/system",
    "/lib/systemd/system",
]
TMP_MOUNT_DEP_DIRS = (
    "local-fs.target.wants",
    "local-fs.target.requires",
)
ETC_TMP_MOUNT = "/etc/systemd/system/tmp.mount"
VENDOR_TMP_MOUNT_PATHS = [
    "/usr/lib/systemd/system/tmp.mount",
    "/lib/systemd/system/tmp.mount",
]
TMP_MOUNT_DROPIN_DIRS = [
    "/etc/systemd/system/tmp.mount.d",
    "/usr/lib/systemd/system/tmp.mount.d",
    "/lib/systemd/system/tmp.mount.d",
]
FSTAB_PATH = "/etc/fstab"
TMPFILES_DIRS = [
    "/etc/tmpfiles.d",
    "/usr/lib/tmpfiles.d",
    "/lib/tmpfiles.d",
]

DEFAULT_TMPFS_SIZE = "50%"
DEFAULT_HUGE_PAGE_MODE = "never"
VALID_HUGE_PAGE_MODES = frozenset({"never", "always", "within_size", "advise"})


def _is_masked(context: SystemContext, path: str) -> bool:
    if context.is_symlink(path):
        target = context.readlink(path)
        if target:
            return target == "/dev/null" or target.endswith("/dev/null")
    return False


def _read_mount_unit(context: SystemContext, path: str) -> dict[str, Any] | None:
    reader = ConfigReader(context, parse_ini, normalize=False)
    try:
        return reader.read_config(path)
    except configparser.Error as e:
        logger.warning("Failed to parse mount unit %s: %s", path, e)
        return None


def _read_tmp_fstab_entry(context: SystemContext) -> dict[str, Any] | None:
    if not context.path_exists(FSTAB_PATH):
        return None
    reader = ConfigReader(context, parse_fstab, normalize=False)
    parsed = reader.read_config(FSTAB_PATH)
    for entry in parsed.get("entries", []):
        if entry.get("mount_point") == "/tmp":
            return entry
    return None


def _collect_shadowed_confs(
    context: SystemContext, directories: list[str]
) -> list[str]:
    """Collects .conf files across directories with basename shadowing, masking, and lexicographic ordering."""
    seen_files: dict[str, str] = {}
    for directory in directories:
        if not context.path_exists(directory):
            continue
        for filename in context.list_directory(directory):
            if not filename.endswith(".conf"):
                continue
            if filename not in seen_files:
                seen_files[filename] = os.path.join(directory, filename)

    paths: list[str] = []
    for filename in sorted(seen_files):
        file_path = seen_files[filename]
        if _is_masked(context, file_path) or not context.path_exists(file_path):
            continue
        if os.path.isdir(context.resolve_path(file_path)):
            continue
        paths.append(file_path)
    return paths


def _is_tmp_mount_wanted(context: SystemContext) -> bool:
    for dep_dir in TMP_MOUNT_DEP_DIRS:
        for base in SYSTEMD_SYSTEM_DIRS:
            link = f"{base}/{dep_dir}/tmp.mount"
            if _is_masked(context, link):
                break
            if context.path_exists(link):
                return True
    return False


def _resolve_tmp_mount(context: SystemContext) -> tuple[bool, str | None]:
    """Resolves whether /tmp is mounted as tmpfs and returns its raw mount options."""
    if _is_masked(context, ETC_TMP_MOUNT):
        return False, None

    use_tmpfs = False
    options_str: str | None = None
    fstab_entry = _read_tmp_fstab_entry(context)
    fstab_auto = fstab_entry is not None and "noauto" not in fstab_entry.get(
        "options", []
    )

    if context.path_exists(ETC_TMP_MOUNT):
        if not (_is_tmp_mount_wanted(context) or fstab_auto):
            return False, None
        unit = _read_mount_unit(context, ETC_TMP_MOUNT)
        mount = unit.get("Mount") if isinstance(unit, dict) else None
        if not isinstance(mount, dict) or mount.get("Type") != "tmpfs":
            return False, None
        use_tmpfs = True
        options_str = mount.get("Options")
    elif fstab_entry is not None:
        if not fstab_auto or fstab_entry.get("fs_type") != "tmpfs":
            return False, None
        use_tmpfs = True
        options_str = ",".join(fstab_entry.get("options", []))
    elif _is_tmp_mount_wanted(context):
        for vendor_path in VENDOR_TMP_MOUNT_PATHS:
            if _is_masked(context, vendor_path):
                return False, None
            if not context.path_exists(vendor_path):
                continue
            unit = _read_mount_unit(context, vendor_path)
            mount = unit.get("Mount") if isinstance(unit, dict) else None
            if isinstance(mount, dict) and mount.get("Type") == "tmpfs":
                use_tmpfs = True
                options_str = mount.get("Options")
            break

    if not use_tmpfs:
        return False, None

    dropin_paths = _collect_shadowed_confs(context, TMP_MOUNT_DROPIN_DIRS)
    if dropin_paths:
        dropin_reader = ConfigReader(context, parse_ini, normalize=False)
        try:
            dropins = dropin_reader.read_merge_configs_from_paths_list(dropin_paths)
        except configparser.Error as e:
            logger.warning("Failed to parse tmp.mount drop-ins: %s", e)
            dropins = {}

        dropin_mount = dropins.get("Mount")
        if isinstance(dropin_mount, dict):
            if "Type" in dropin_mount and dropin_mount["Type"] != "tmpfs":
                return False, None
            if "Options" in dropin_mount:
                options_str = dropin_mount["Options"]

    return True, options_str


def _scan_clean_on_boot(context: SystemContext) -> bool:
    """Checks tmpfiles.d rules (respecting directory precedence and masking) for /tmp boot cleanup."""
    reader = ConfigReader(context, parse_tmpfiles, normalize=False)
    tmp_rule_seen = False

    for file_path in _collect_shadowed_confs(context, TMPFILES_DIRS):
        parsed = reader.read_config(file_path)
        for rule in parsed.get("rules", []):
            rule_type = rule.get("type", "")
            rule_path = rule.get("path", "")
            if rule_path == "/tmp" and not tmp_rule_seen:
                tmp_rule_seen = True
                if rule_type.startswith("D"):
                    return True
            elif rule_path == "/tmp/*" and rule_type.startswith("R"):
                return True

    return False


@boot_tmp.scanner()
def scan(context: SystemContext) -> Tmp | None:
    use_tmpfs, raw_options = _resolve_tmp_mount(context)
    clean_on_boot = _scan_clean_on_boot(context)

    if not use_tmpfs and not clean_on_boot:
        return None

    mod = Tmp()
    if use_tmpfs:
        mod.useTmpfs = True
        if raw_options:
            opts = parse_mount_options(raw_options)
            size = opts.get("size")
            if size and size != DEFAULT_TMPFS_SIZE:
                mod.tmpfsSize = size

            huge = opts.get("huge")
            if huge:
                if huge not in VALID_HUGE_PAGE_MODES:
                    logger.warning("Ignoring invalid tmpfs huge page mode: %r", huge)
                elif huge != DEFAULT_HUGE_PAGE_MODE:
                    mod.tmpfsHugeMemoryPages = huge

    if clean_on_boot:
        mod.cleanOnBoot = True

    return mod
