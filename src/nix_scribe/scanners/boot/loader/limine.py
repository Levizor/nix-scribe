"""Limine bootloader scanner.

Detects Limine from ``limine.conf`` / ``limine.cfg`` under ``/boot``, ``/efi``,
``/``, or EFI vendor subdirectories, from Limine EFI binaries, or from BIOS
``limine-bios.sys`` / ``limine.sys`` stage-2 files. Maps global style, interface,
terminal, editor, checksum, and uniform Linux framebuffer resolution options.
Shared ``timeout`` is intentionally omitted (belongs to ``boot.loader.timeout``).
"""

import posixpath
from pathlib import Path
from typing import Any

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.limine import (
    parse_limine_cfg,
    parse_limine_conf,
    parse_limine_uri,
)
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.boot.loader.limine import (
    Limine,
    LimineStyle,
    LimineStyleGraphicalTerminal,
    LimineStyleInterface,
)

limine = Scanner("boot.loader.limine")

EFI_ROOT_PATHS = (
    "/boot/efi/EFI",
    "/boot/EFI",
    "/efi/EFI",
)
# Ordered from most standard ESP/boot locations to legacy root paths.
CONFIG_SEARCH_PATHS = (
    "/boot/limine.conf",
    "/boot/limine/limine.conf",
    "/boot/EFI/limine/limine.conf",
    "/boot/efi/EFI/limine/limine.conf",
    "/boot/EFI/BOOT/limine.conf",
    "/boot/efi/EFI/BOOT/limine.conf",
    "/efi/limine.conf",
    "/efi/limine/limine.conf",
    "/efi/EFI/limine/limine.conf",
    "/efi/EFI/BOOT/limine.conf",
    "/limine/limine.conf",
    "/limine.conf",
    "/boot/limine.cfg",
    "/boot/limine/limine.cfg",
    "/boot/EFI/limine/limine.cfg",
    "/boot/efi/EFI/limine/limine.cfg",
    "/boot/EFI/BOOT/limine.cfg",
    "/boot/efi/EFI/BOOT/limine.cfg",
    "/efi/limine.cfg",
    "/efi/limine/limine.cfg",
    "/efi/EFI/limine/limine.cfg",
    "/efi/EFI/BOOT/limine.cfg",
    "/limine/limine.cfg",
    "/limine.cfg",
)
BIOS_STAGE2_PATHS = (
    "/boot/limine/limine-bios.sys",
    "/boot/limine-bios.sys",
    "/limine/limine-bios.sys",
    "/limine-bios.sys",
    "/boot/limine/limine.sys",
    "/boot/limine.sys",
)
CONFIG_FILENAMES = ("limine.conf", "limine.cfg")
VALID_WALLPAPER_STYLES = frozenset({"centered", "stretched", "tiled"})
# Only path-free Limine global options are forwarded to extraConfig; timeout and
# default_entry are owned by boot.loader.timeout and limine.nix respectively.
EXTRA_CONFIG_KEYS = (
    "serial",
    "serial_baudrate",
    "quiet",
    "verbose",
    "remember_last_entry",
)


def _find_config_path(context: SystemContext) -> str | None:
    for path in CONFIG_SEARCH_PATHS:
        if context.is_file(path):
            return path

    # Vendor subdirectories vary across installs (e.g. EFI/arch-limine, EFI/BOOT).
    for efi_root in EFI_ROOT_PATHS:
        if not context.is_dir(efi_root):
            continue
        for vendor_dir in context.list_directory(efi_root, full_paths=True):
            if not context.is_dir(vendor_dir):
                continue
            entries = context.list_directory(vendor_dir)
            for target_name in CONFIG_FILENAMES:
                for entry in entries:
                    if entry.lower() == target_name:
                        candidate = f"{vendor_dir}/{entry}"
                        if context.is_file(candidate):
                            return candidate
    return None


def _has_limine_efi_binary(context: SystemContext) -> bool:
    for efi_root in EFI_ROOT_PATHS:
        if not context.is_dir(efi_root):
            continue
        for vendor_dir in context.list_directory(efi_root, full_paths=True):
            if not context.is_dir(vendor_dir):
                continue
            vendor_name = posixpath.basename(vendor_dir).lower()
            is_limine_dir = vendor_name == "limine" or vendor_name.endswith("-limine")
            for entry in context.list_directory(vendor_dir):
                lower = entry.lower()
                if not lower.endswith(".efi"):
                    continue
                if (lower.startswith("limine") or is_limine_dir) and context.is_file(
                    f"{vendor_dir}/{entry}"
                ):
                    return True
    return False


def _partition_root_for_config(conf_path: str) -> str:
    for prefix in ("/boot/efi/", "/efi/", "/boot/"):
        if conf_path.startswith(prefix):
            return prefix.rstrip("/")
    return "/"


def _first(globals_map: dict[str, list[str]], *keys: str) -> str | None:
    for key in keys:
        values = globals_map.get(key)
        if values:
            return values[-1]
    return None


def _all_values(globals_map: dict[str, list[str]], *keys: str) -> list[str]:
    result: list[str] = []
    for key in keys:
        result.extend(globals_map.get(key, ()))
    return result


def _load_wallpapers(
    context: SystemContext,
    conf_path: str,
    raw_uris: list[str],
) -> list[Asset]:
    partition_root = _partition_root_for_config(conf_path)
    assets: list[Asset] = []
    seen_targets: set[str] = set()

    for uri in raw_uris:
        parsed = parse_limine_uri(uri)
        if parsed is None:
            continue
        resource, rel_path = parsed
        if resource != "boot()":
            continue
        full_path = posixpath.normpath(
            posixpath.join(partition_root, rel_path.lstrip("/"))
        )
        if not context.is_file(full_path):
            continue
        content = context.read_file_bytes(full_path)
        if content is None:
            continue

        base_name = Path(rel_path).name
        target = f"boot-loader-limine-{base_name}"
        if target in seen_targets:
            stem = Path(base_name).stem
            suffix = Path(base_name).suffix
            idx = 2
            while f"boot-loader-limine-{stem}-{idx}{suffix}" in seen_targets:
                idx += 1
            target = f"boot-loader-limine-{stem}-{idx}{suffix}"
        seen_targets.add(target)
        assets.append(Asset(target, content))

    return assets


def _apply_style(
    context: SystemContext,
    conf_path: str,
    globals_map: dict[str, list[str]],
    mod: Limine,
) -> None:
    style = LimineStyle()
    has_style = False

    wallpapers = _load_wallpapers(
        context, conf_path, _all_values(globals_map, "wallpaper", "term_wallpaper")
    )
    if wallpapers:
        style.wallpapers = wallpapers
        has_style = True

    wallpaper_style = _first(globals_map, "wallpaper_style", "term_wallpaper_style")
    if wallpaper_style and wallpaper_style.lower() in VALID_WALLPAPER_STYLES:
        style.wallpaperStyle = wallpaper_style.lower()
        has_style = True

    backdrop = _first(globals_map, "backdrop", "term_backdrop")
    if backdrop:
        style.backdrop = backdrop
        has_style = True

    iface = LimineStyleInterface()
    has_iface = False
    for target, keys in (
        ("resolution", ("interface_resolution",)),
        ("branding", ("interface_branding",)),
        ("brandingColor", ("interface_branding_colour", "interface_branding_color")),
        ("helpColor", ("interface_help_colour", "interface_help_color")),
        (
            "helpColorBright",
            ("interface_help_colour_bright", "interface_help_color_bright"),
        ),
    ):
        val = _first(globals_map, *keys)
        if val:
            setattr(iface, target, val)
            has_iface = True

    help_hidden = parse_bool(_first(globals_map, "interface_help_hidden"))
    if help_hidden is not None:
        iface.helpHidden = help_hidden
        has_iface = True

    if has_iface:
        style.interface = iface
        has_style = True

    term = LimineStyleGraphicalTerminal()
    has_term = False

    graphics = parse_bool(_first(globals_map, "graphics"))
    if graphics is not None:
        term.enable = graphics
        has_term = True

    for target, key in (
        ("font_scale", "term_font_scale"),
        ("palette", "term_palette"),
        ("brightPalette", "term_palette_bright"),
        ("foreground", "term_foreground"),
        ("background", "term_background"),
        ("brightForeground", "term_foreground_bright"),
        ("brightBackground", "term_background_bright"),
    ):
        val = _first(globals_map, key)
        if val:
            setattr(term, target, val)
            has_term = True

    for target, key in (
        ("font_spacing", "term_font_spacing"),
        ("margin", "term_margin"),
        ("marginGradient", "term_margin_gradient"),
    ):
        num = parse_int(_first(globals_map, key))
        if num is not None:
            setattr(term, target, num)
            has_term = True

    if has_term:
        style.graphicalTerminal = term
        has_style = True

    if has_style:
        mod.style = style


def _uniform_linux_resolution(entries: list[dict[str, Any]]) -> str | None:
    resolutions: set[str] = set()
    for entry in entries:
        options = entry.get("options", {})
        protocols = options.get("protocol")
        if not protocols or protocols[-1].lower() != "linux":
            continue
        res_values = options.get("resolution")
        if not res_values:
            return None
        resolutions.add(res_values[-1])
    if len(resolutions) == 1:
        return next(iter(resolutions))
    return None


@limine.scanner()
def scan(context: SystemContext) -> Limine | None:
    conf_path = _find_config_path(context)
    has_limine_efi = _has_limine_efi_binary(context)
    has_bios_stage2 = any(context.is_file(p) for p in BIOS_STAGE2_PATHS)

    # Require a Limine config, Limine-named EFI binary/dir, or BIOS stage-2 file;
    # never trigger on generic EFI/BOOT/BOOTX64.EFI or /usr/bin/limine alone.
    if not (conf_path or has_limine_efi or has_bios_stage2):
        return None

    mod = Limine(enable=True)

    has_efi_conf = bool(conf_path and "/efi/" in conf_path.lower())
    is_efi = has_limine_efi or has_efi_conf or context.path_exists("/sys/firmware/efi")
    if is_efi:
        mod.efiSupport = True
        if has_bios_stage2:
            mod.biosSupport = True
    elif has_bios_stage2:
        mod.efiSupport = False
        mod.biosSupport = True

    if conf_path:
        parser = (
            parse_limine_cfg
            if conf_path.lower().endswith(".cfg")
            else parse_limine_conf
        )
        # Keep raw strings so hex colors like 000000 or 123456 are not coerced to ints.
        reader = ConfigReader(context, parser, normalize=False)
        parsed = reader.read_config(conf_path)
        globals_map: dict[str, list[str]] = parsed.get("globals", {})
        entries: list[dict[str, Any]] = parsed.get("entries", [])

        editor = parse_bool(_first(globals_map, "editor_enabled"))
        if editor is not None:
            mod.enableEditor = editor

        panic = parse_bool(_first(globals_map, "hash_mismatch_panic"))
        if panic is not None:
            mod.panicOnChecksumMismatch = panic

        resolution = _uniform_linux_resolution(entries)
        if resolution:
            mod.resolution = resolution

        extra_lines = [
            f"{key}: {val}"
            for key in EXTRA_CONFIG_KEYS
            if (val := _first(globals_map, key)) is not None
        ]
        if extra_lines:
            mod.extraConfig = "\n".join(extra_lines)

        _apply_style(context, conf_path, globals_map, mod)

    return mod
