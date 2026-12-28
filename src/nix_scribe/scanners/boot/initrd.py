"""Scan initramfs kernel modules for ``boot.initrd``.

Reads Arch ``/etc/mkinitcpio.conf`` (+ ``/etc/mkinitcpio.conf.d/*.conf``),
Fedora ``/etc/dracut.conf`` (+ ``/etc/dracut.conf.d/*.conf`` ``force_drivers``),
and Debian/Ubuntu ``/etc/initramfs-tools/modules``.

``availableKernelModules`` and ``luks.devices`` are intentionally omitted because
they belong to ``nixos-generate-config`` / ``hardware-configuration.nix``.
"""

from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kernel import parse_modules
from nix_scribe.lib.parsers.mkinitcpio import parse_mkinitcpio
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
    if (content := context.read_optional_file(base_path)) is not None:
        chunks.append(content)

    for path in context.list_files(dropin_dir, suffix=".conf"):
        if (content := context.read_optional_file(path)) is not None:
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
