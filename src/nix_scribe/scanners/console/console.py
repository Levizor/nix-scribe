"""Scan virtual console keymap, font, packages, and early initrd setup across distros.

Reads `/etc/vconsole.conf` (Arch/Fedora), Debian/Ubuntu `/etc/default/keyboard` and
`/etc/default/console-setup` (including `FONTFACE`/`FONTSIZE` for Terminus), plus Arch
`mkinitcpio` hooks and Debian/Ubuntu `initramfs-tools` `KEYMAP` for `console.earlySetup`.
Emits `console.packages` and package claims when `console.font` needs a non-`kbd` font package.
"""

import logging

from nix_scribe.export.expr import nix_raw, nix_with_expr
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
# NixOS links only pkgs.kbd by default; non-kbd console fonts require their package in console.packages.
CONSOLE_FONT_PACKAGES: tuple[tuple[str, str], ...] = (
    ("ter-powerline-", "powerline-fonts"),
    ("ter-", "terminus_font"),
    ("spleen-", "spleen"),
    ("tamzen", "tamzen"),
    ("tamsyn", "tamsyn"),
    ("cozette", "cozette"),
    ("unifont", "unifont"),
    ("gohufont", "gohufont"),
    ("scientifica", "scientifica"),
)
DEBIAN_TERMINUS_STYLES = {
    "terminus": "n",
    "terminusbold": "b",
    "terminusboldvga": "v",
}
TERMINUS_HEIGHTS = frozenset({"12", "14", "16", "20", "22", "24", "28", "32"})
TERMINUS_VGA_HEIGHTS = frozenset({"14", "16"})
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


def _detect_debian_terminus_font(console_setup: dict) -> str | None:
    raw_face = console_setup.get("FONTFACE")
    raw_size = console_setup.get("FONTSIZE")
    if raw_face is None or raw_size is None:
        return None

    style = DEBIAN_TERMINUS_STYLES.get(str(raw_face).strip().lower())
    if style is None:
        return None

    size = str(raw_size).strip().lower()
    height = size.split("x")[-1]
    if height not in TERMINUS_HEIGHTS:
        return None
    if style == "v" and height not in TERMINUS_VGA_HEIGHTS:
        return None
    if style == "b" and height == "12":
        style = "n"

    return f"ter-v{height}{style}"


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
    return _detect_debian_terminus_font(console_setup)


def _detect_font_package(font: str | None) -> str | None:
    if not font or font.startswith("/"):
        return None
    lowered = font.lower()
    for prefix, pkg in CONSOLE_FONT_PACKAGES:
        if lowered.startswith(prefix):
            return pkg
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
                content = context.read_file(path)
                if content is not None:
                    contents.append(content)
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
        font_pkg = _detect_font_package(font)
        if font_pkg is not None:
            mod.packages = nix_with_expr("pkgs", [nix_raw(font_pkg)])
            mod.claim(font_pkg)
    if _detect_early_setup(context):
        mod.earlySetup = True

    return mod
