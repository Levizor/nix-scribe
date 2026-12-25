"""Scan initramfs kernel modules for ``boot.initrd``.

Reads Arch ``/etc/mkinitcpio.conf`` (+ ``/etc/mkinitcpio.conf.d/*.conf``),
Fedora ``/etc/dracut.conf`` (+ ``/etc/dracut.conf.d/*.conf`` ``force_drivers``),
and Debian/Ubuntu ``/etc/initramfs-tools/modules``.

``availableKernelModules`` and ``luks.devices`` are intentionally omitted because
they belong to ``nixos-generate-config`` / ``hardware-configuration.nix``.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kernel import parse_modules
from nix_scribe.lib.parsers.mkinitcpio import parse_mkinitcpio
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.boot.initrd import Initrd

initrd = Scanner("boot.initrd", phase=ScannerPhase.NORMAL)

MKINITCPIO_CONF = "/etc/mkinitcpio.conf"
MKINITCPIO_DROPIN_DIR = "/etc/mkinitcpio.conf.d"
DRACUT_CONF = "/etc/dracut.conf"
DRACUT_DROPIN_DIR = "/etc/dracut.conf.d"
INITRAMFS_MODULES_PATH = "/etc/initramfs-tools/modules"


def _read_shell_conf(
    context: SystemContext, base_path: str, dropin_dir: str
) -> dict[str, list[str]]:
    # Join base and sorted drop-ins before parsing so `=` overrides and `+=` appends work in order.
    chunks: list[str] = []
    if context.is_file(base_path):
        content = context.read_file(base_path)
        if content is not None:
            chunks.append(content)

    if context.is_dir(dropin_dir):
        for entry in sorted(context.list_directory(dropin_dir)):
            if not entry.endswith(".conf"):
                continue
            path = posixpath.join(dropin_dir, entry)
            if context.is_file(path):
                content = context.read_file(path)
                if content is not None:
                    chunks.append(content)

    if not chunks:
        return {}
    return parse_mkinitcpio("\n".join(chunks))


@initrd.scanner()
def scan(context: SystemContext) -> Initrd | None:
    kernel_modules: list[str] = []

    mkinitcpio_conf = _read_shell_conf(context, MKINITCPIO_CONF, MKINITCPIO_DROPIN_DIR)
    kernel_modules.extend(mkinitcpio_conf.get("MODULES", []))

    dracut_conf = _read_shell_conf(context, DRACUT_CONF, DRACUT_DROPIN_DIR)
    kernel_modules.extend(dracut_conf.get("force_drivers", []))

    if context.is_file(INITRAMFS_MODULES_PATH):
        modules_reader = ConfigReader(context, parse_modules, normalize=False)
        modules_data = modules_reader.read_config(INITRAMFS_MODULES_PATH)
        kernel_modules.extend(modules_data.get("modules", []))

    if not kernel_modules:
        return None

    return Initrd(kernelModules=sorted(dict.fromkeys(kernel_modules)))
