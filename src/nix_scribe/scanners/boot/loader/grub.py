"""GRUB bootloader scanner.

Detects an installed GRUB configuration from /boot/grub/grub.cfg (Debian/Ubuntu/Arch),
/boot/grub2/grub.cfg (Fedora/RHEL), or a GRUB EFI binary under /boot/efi/EFI, /boot/EFI,
or /efi/EFI, then maps /etc/default/grub settings, EFI mode, and ZFS support.
"""

import logging
from pathlib import Path
from typing import Any

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.boot.loader.grub import Grub

logger = logging.getLogger(__name__)

grub = Scanner("boot.loader.grub")

GRUB_DEFAULT_PATH = "/etc/default/grub"
GRUB_CONFIG_PATHS = (
    "/boot/grub/grub.cfg",
    "/boot/grub2/grub.cfg",
)
EFI_ROOT_PATHS = (
    "/boot/efi/EFI",
    "/boot/EFI",
    "/efi/EFI",
)


def _has_grub_efi_binary(context: SystemContext) -> bool:
    for efi_root in EFI_ROOT_PATHS:
        if not context.is_dir(efi_root):
            continue
        for vendor_dir in context.list_directory(efi_root, full_paths=True):
            if not context.is_dir(vendor_dir):
                continue
            for entry in context.list_directory(vendor_dir):
                lower = entry.lower()
                if (
                    lower.startswith("grub")
                    and lower.endswith(".efi")
                    and context.is_file(f"{vendor_dir}/{entry}")
                ):
                    return True
    return False


def _analyze_config(config: dict[str, Any], mod: Grub, context: SystemContext) -> None:
    if "GRUB_TIMEOUT_STYLE" in config:
        mod.timeoutStyle = config["GRUB_TIMEOUT_STYLE"]

    if "GRUB_DEFAULT" in config:
        # ConfigReader normalizes "0" to int; NixOS applies toString and defaults to "0".
        mod.default = str(config["GRUB_DEFAULT"])

    if "GRUB_DISABLE_OS_PROBER" in config:
        mod.useOSProber = str(config["GRUB_DISABLE_OS_PROBER"]).lower() == "false"

    if "GRUB_ENABLE_CRYPTODISK" in config:
        val = str(config["GRUB_ENABLE_CRYPTODISK"]).lower()
        mod.enableCryptodisk = val in ("y", "yes", "true")

    if "GRUB_BACKGROUND" in config:
        bg_path = config["GRUB_BACKGROUND"]
        if context.path_exists(bg_path):
            try:
                content = context.read_file_bytes(bg_path)
                target_filename = f"boot-loader-grub-{Path(bg_path).name}"
                mod.splashImage = Asset(target_filename, content)
            except Exception as e:
                logger.warning(f"Failed to read GRUB splash image: {e}")


@grub.scanner()
def scan(context: SystemContext) -> Grub | None:
    # Require a generated grub.cfg or installed GRUB EFI binary; /etc/default/grub
    # and grub-install/grub-mkconfig are often present on systems booting Limine
    # or systemd-boot and would otherwise cause false positives.
    has_config = any(context.is_file(path) for path in GRUB_CONFIG_PATHS)
    if not (has_config or _has_grub_efi_binary(context)):
        return None

    has_default = context.is_file(GRUB_DEFAULT_PATH)

    mod = Grub(enable=True)

    if context.path_exists("/sys/firmware/efi"):
        mod.efiSupport = True
        # grub.nix asserts mirroredBoots != [] even with efiSupport; "nodev" satisfies
        # it and skips the BIOS install while still installing the EFI binary.
        mod.device = "nodev"

    if context.path_exists("/etc/fstab"):
        try:
            if "zfs" in context.read_file("/etc/fstab"):
                mod.zfsSupport = True
        except Exception:
            pass

    if not mod.zfsSupport and context.path_exists("/proc/mounts"):
        try:
            if "zfs" in context.read_file("/proc/mounts"):
                mod.zfsSupport = True
        except Exception:
            pass

    if has_default:
        try:
            reader = ConfigReader(context, parse_kv)
            config = reader.read_config(GRUB_DEFAULT_PATH)
            _analyze_config(config, mod, context)
        except Exception as e:
            logger.warning(f"Failed to parse GRUB config: {e}")

    return mod
