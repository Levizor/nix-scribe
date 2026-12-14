"""Scan virtual console keymap, font, and early initrd setup across distros.

Reads `/etc/vconsole.conf` (Arch/Fedora), Debian/Ubuntu `/etc/default/keyboard` and
`/etc/default/console-setup`, plus Arch `mkinitcpio` hooks and Debian/Ubuntu
`initramfs-tools` `KEYMAP` for `console.earlySetup`.
"""

import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.mkinitcpio import parse_mkinitcpio
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.console.console import Console

logger = logging.getLogger(__name__)

console = Scanner("console", phase=ScannerPhase.NORMAL)

VCONSOLE_CONF_PATHS = ["/etc/vconsole.conf"]
CONSOLE_SETUP_PATHS = ["/etc/default/console-setup"]
KEYBOARD_CONF_PATHS = ["/etc/default/keyboard"]
MKINITCPIO_PATHS = ["/etc/mkinitcpio.conf", "/etc/mkinitcpio.conf.d"]
INITRAMFS_CONF_PATHS = ["/etc/initramfs-tools/initramfs.conf"]

EARLY_SETUP_HOOKS = frozenset({"keymap", "consolefont", "sd-vconsole"})
FONT_SUFFIXES = (".psfu.gz", ".psf.gz", ".psfu", ".psf")
XKB_TO_KBD_KEYMAP = {
    "be": "be-latin1",
    "bg": "bg_bds-utf8",
    "br": "br-abnt2",
    "ch": "sg-latin1",
    "ee": "et",
    "gb": "uk",
    "hr": "croat",
    "is": "is-latin1",
    "jp": "jp106",
    "kz": "kazakh",
    "latam": "la-latin1",
    "pt": "pt-latin1",
    "rs": "sr-cy",
    "se": "sv-latin1",
    "si": "slovene",
    "sk": "sk-qwertz",
    "tj": "tj_alt-UTF8",
    "tr": "trq",
}
XKB_VARIANT_TO_KBD_KEYMAP = {
    ("bg", "phonetic"): "bg_pho-utf8",
    ("ch", "fr"): "fr_CH",
    ("rs", "latin"): "sr-latin",
    ("sk", "qwerty"): "sk-qwerty",
    ("tr", "f"): "trf",
    ("us", "colemak"): "colemak",
    ("us", "dvorak"): "dvorak",
}


def _normalize_font(value: str) -> str:
    font = value.strip()
    if font.startswith("/"):
        return font
    for suffix in FONT_SUFFIXES:
        if font.endswith(suffix):
            return font[: -len(suffix)]
    return font


def _read_kv_paths(context: SystemContext, paths: list[str]) -> dict:
    return ConfigReader(context, parse_kv).read_merge_configs_from_paths_list(paths)


def _detect_keymap(
    vconsole: dict,
    keyboard: dict,
) -> str | None:
    raw_keymap = vconsole.get("KEYMAP")
    if raw_keymap is not None:
        keymap = str(raw_keymap).strip()
        # "@kernel" is systemd-vconsole-setup's sentinel for keeping the built-in kernel keymap.
        if keymap and keymap != "@kernel":
            return keymap

    # Debian/Ubuntu store console keymaps as XKB layout/variant names that must be translated to kbd keymaps.
    raw_xkb_layout = keyboard.get("XKBLAYOUT")
    if raw_xkb_layout is not None:
        primary = str(raw_xkb_layout).split(",", 1)[0].strip()
        if primary:
            raw_xkb_variant = keyboard.get("XKBVARIANT")
            variant = (
                str(raw_xkb_variant).split(",", 1)[0].strip()
                if raw_xkb_variant is not None
                else ""
            )
            if variant and (primary, variant) in XKB_VARIANT_TO_KBD_KEYMAP:
                return XKB_VARIANT_TO_KBD_KEYMAP[(primary, variant)]
            return XKB_TO_KBD_KEYMAP.get(primary, primary)

    return None


def _detect_font(
    vconsole: dict,
    console_setup: dict,
) -> str | None:
    for source in (vconsole, console_setup):
        raw_font = source.get("FONT")
        if raw_font is not None:
            font = _normalize_font(str(raw_font))
            if font:
                return font
    return None


def _detect_early_setup(context: SystemContext) -> bool:
    contents: list[str] = []
    for path in MKINITCPIO_PATHS:
        if not context.path_exists(path):
            continue
        try:
            if context.is_dir(path):
                contents.extend(context.read_directory_files(path))
            else:
                contents.append(context.read_file(path))
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read %s: %s", path, e)

    if contents:
        hooks = parse_mkinitcpio("\n".join(contents)).get("HOOKS", [])
        if any(hook in EARLY_SETUP_HOOKS for hook in hooks):
            return True

    initramfs_conf = _read_kv_paths(context, INITRAMFS_CONF_PATHS)
    raw_keymap = initramfs_conf.get("KEYMAP")
    if raw_keymap is not None and str(raw_keymap).strip().lower() in (
        "y",
        "yes",
        "1",
        "true",
        "on",
    ):
        return True

    return False


@console.scanner()
def scan(context: SystemContext) -> Console | None:
    vconsole = _read_kv_paths(context, VCONSOLE_CONF_PATHS)
    console_setup = _read_kv_paths(context, CONSOLE_SETUP_PATHS)
    keyboard = _read_kv_paths(context, KEYBOARD_CONF_PATHS)

    keymap = _detect_keymap(vconsole, keyboard)
    font = _detect_font(vconsole, console_setup)

    if keymap is None and font is None:
        return None

    mod = Console()
    if keymap is not None:
        mod.keyMap = keymap
    if font is not None:
        mod.font = font
    if _detect_early_setup(context):
        mod.earlySetup = True

    return mod
