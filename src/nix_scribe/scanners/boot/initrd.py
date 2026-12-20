"""Scan initramfs kernel modules and LUKS devices for ``boot.initrd``.

Reads Arch ``/etc/mkinitcpio.conf`` (+ ``/etc/mkinitcpio.conf.d/*.conf``),
Fedora ``/etc/dracut.conf`` (+ ``/etc/dracut.conf.d/*.conf``), Debian/Ubuntu
``/etc/initramfs-tools/modules``, and ``/etc/crypttab.initramfs`` /
``/etc/crypttab``.

Skips ``preLVM`` (removed with NixOS scripted stage 1), non-LUKS/random-key
swap entries, and keeps ``timeout=`` in ``crypttabExtraOpts`` because NixOS's
``luks.devices.<name>.timeout`` powers off the machine on expiry.
"""

import posixpath
import re
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.crypttab import parse_crypttab, parse_crypttab_options
from nix_scribe.lib.parsers.kernel import parse_modules
from nix_scribe.lib.parsers.mkinitcpio import parse_mkinitcpio
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.boot.initrd import Initrd, Luks, LuksDevice

initrd = Scanner("boot.initrd", phase=ScannerPhase.NORMAL)

MKINITCPIO_CONF = "/etc/mkinitcpio.conf"
MKINITCPIO_DROPIN_DIR = "/etc/mkinitcpio.conf.d"
DRACUT_CONF = "/etc/dracut.conf"
DRACUT_DROPIN_DIR = "/etc/dracut.conf.d"
INITRAMFS_MODULES_PATH = "/etc/initramfs-tools/modules"
CRYPTTAB_PATHS = ["/etc/crypttab.initramfs", "/etc/crypttab"]

_DEVICE_SPEC_PREFIXES = (
    ("UUID=", "/dev/disk/by-uuid/"),
    ("PARTUUID=", "/dev/disk/by-partuuid/"),
    ("LABEL=", "/dev/disk/by-label/"),
    ("PARTLABEL=", "/dev/disk/by-partlabel/"),
)

_RANDOM_KEY_FILES = frozenset({"/dev/urandom", "/dev/random", "/dev/hw_random"})
_NON_LUKS_OPTS = frozenset({"plain", "bitlk", "tcrypt", "swap", "tmp"})
_TRUTHY_VALUES = frozenset({"1", "yes", "true", "on"})
_SECONDS_RE = re.compile(r"^(\d+)(?:s|sec|secs)?$")


def _read_shell_conf(
    context: SystemContext, base_path: str, dropin_dir: str
) -> dict[str, list[str]]:
    # Join base and sorted drop-ins before parsing so `=` overrides and `+=` appends work in order.
    chunks: list[str] = []
    if context.is_file(base_path):
        chunks.append(context.read_file(base_path))

    if context.is_dir(dropin_dir):
        for entry in sorted(context.list_directory(dropin_dir)):
            if not entry.endswith(".conf"):
                continue
            path = posixpath.join(dropin_dir, entry)
            if context.is_file(path):
                chunks.append(context.read_file(path))

    if not chunks:
        return {}
    return parse_mkinitcpio("\n".join(chunks))


def _resolve_device_spec(spec: str) -> str:
    for prefix, target_dir in _DEVICE_SPEC_PREFIXES:
        if spec.startswith(prefix):
            return target_dir + spec[len(prefix) :]
    return spec


def _parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_timeout_seconds(raw: str | None) -> int | None:
    if raw is None:
        return None
    match = _SECONDS_RE.match(raw.strip())
    if not match:
        return None
    return int(match.group(1))


def _build_luks_device(entry: dict[str, Any]) -> LuksDevice | None:
    key_file: str | None = entry.get("key_file")
    if key_file in _RANDOM_KEY_FILES:
        return None

    raw_opts: list[str] = entry.get("options", [])
    opts = parse_crypttab_options(raw_opts)
    if any(opt in _NON_LUKS_OPTS for opt in opts):
        return None

    device = _resolve_device_spec(entry["device"])
    luks_dev = LuksDevice(device=device)
    if key_file is not None:
        luks_dev.keyFile = key_file

    # NixOS emits both workqueue flags when bypassWorkqueues is true.
    bypass_workqueues = "no-read-workqueue" in opts and "no-write-workqueue" in opts
    if bypass_workqueues:
        luks_dev.bypassWorkqueues = True

    extra_opts: list[str] = []
    for raw_opt in raw_opts:
        key, sep, val = raw_opt.partition("=")
        key = key.strip()
        val_or_none = val.strip() if sep else None

        if key == "discard":
            luks_dev.allowDiscards = True
        elif key in ("no-read-workqueue", "no-write-workqueue") and bypass_workqueues:
            continue
        elif key == "header" and val_or_none:
            luks_dev.header = val_or_none
        elif (
            key == "keyfile-offset" and (offset := _parse_int(val_or_none)) is not None
        ):
            luks_dev.keyFileOffset = offset
        elif key == "keyfile-size" and (size := _parse_int(val_or_none)) is not None:
            luks_dev.keyFileSize = size
        elif (
            key == "keyfile-timeout"
            and (timeout := _parse_timeout_seconds(val_or_none)) is not None
        ):
            luks_dev.keyFileTimeout = timeout
        elif key == "try-empty-password" and (
            val_or_none is None or val_or_none.lower() in _TRUTHY_VALUES
        ):
            luks_dev.tryEmptyPassphrase = True
        else:
            extra_opts.append(raw_opt)

    if extra_opts:
        luks_dev.crypttabExtraOpts = extra_opts

    return luks_dev


def _scan_luks_devices(context: SystemContext) -> dict[str, LuksDevice]:
    reader = ConfigReader(context, parse_crypttab, normalize=False)
    for path in CRYPTTAB_PATHS:
        if not context.is_file(path):
            continue
        data = reader.read_config(path)
        devices: dict[str, LuksDevice] = {}
        for entry in data.get("entries", []):
            dev = _build_luks_device(entry)
            if dev is not None:
                devices[entry["name"]] = dev
        # First existing file wins; Arch sd-encrypt uses /etc/crypttab.initramfs in place of /etc/crypttab.
        return devices
    return {}


@initrd.scanner()
def scan(context: SystemContext) -> Initrd | None:
    kernel_modules: list[str] = []
    available_modules: list[str] = []

    mkinitcpio_conf = _read_shell_conf(context, MKINITCPIO_CONF, MKINITCPIO_DROPIN_DIR)
    kernel_modules.extend(mkinitcpio_conf.get("MODULES", []))

    dracut_conf = _read_shell_conf(context, DRACUT_CONF, DRACUT_DROPIN_DIR)
    kernel_modules.extend(dracut_conf.get("force_drivers", []))
    available_modules.extend(dracut_conf.get("add_drivers", []))

    if context.is_file(INITRAMFS_MODULES_PATH):
        modules_reader = ConfigReader(context, parse_modules, normalize=False)
        modules_data = modules_reader.read_config(INITRAMFS_MODULES_PATH)
        kernel_modules.extend(modules_data.get("modules", []))

    luks_devices = _scan_luks_devices(context)

    if not kernel_modules and not available_modules and not luks_devices:
        return None

    mod = Initrd()
    if kernel_modules:
        mod.kernelModules = sorted(dict.fromkeys(kernel_modules))
    if available_modules:
        mod.availableKernelModules = sorted(dict.fromkeys(available_modules))
    if luks_devices:
        mod.luks = Luks(devices=luks_devices)
        mod.claim("cryptsetup")

    return mod
