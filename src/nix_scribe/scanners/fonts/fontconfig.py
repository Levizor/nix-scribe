"""Scan system Fontconfig XML configuration for `fonts.fontconfig`.

Reads `/etc/fonts/conf.d/*.conf` (standard across Ubuntu, Fedora, and Arch) and
`/etc/fonts/local.conf` (which overrides drop-in defaults). Extracts global
rendering edits, bitmap font rejection, generic `defaultFonts` preferences, and
user-defined family aliases from `local.conf`. Custom `aliases` are only read
from `local.conf` so stock distro `conf.d` metric-alias files are not echoed.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.fontconfig import parse_fontconfig
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.fonts.fontconfig import (
    Fontconfig,
    FontconfigAliasesEntry,
    FontconfigDefaultFonts,
    FontconfigHinting,
)

fontconfig = Scanner("fonts.fontconfig", phase=ScannerPhase.NORMAL)

CONF_D_DIR = "/etc/fonts/conf.d"
LOCAL_CONF_PATH = "/etc/fonts/local.conf"
VENDOR_FONTCONFIG_PREFIXES = (
    "/usr/share/fontconfig/",
    "/usr/share/fonts/",
    # Debian/Ubuntu ship stock font rules in /etc/fonts/conf.avail/ and symlink them relatively.
    "/etc/fonts/conf.avail/",
)

DEFAULT_FONT_FAMILIES = {
    "serif": "serif",
    "sans-serif": "sansSerif",
    "monospace": "monospace",
    "emoji": "emoji",
}

HINTSTYLE_MAP = {
    "hintnone": "none",
    "none": "none",
    "hintslight": "slight",
    "slight": "slight",
    "hintmedium": "medium",
    "medium": "medium",
    "hintfull": "full",
    "full": "full",
}

LCDFILTER_MAP = {
    "lcdnone": "none",
    "none": "none",
    "lcddefault": "default",
    "default": "default",
    "lcdlight": "light",
    "light": "light",
    "lcdlegacy": "legacy",
    "legacy": "legacy",
}

RGBA_VALUES = frozenset({"rgb", "bgr", "vrgb", "vbgr", "none"})
BINDING_VALUES = frozenset({"same", "weak", "strong"})


def _build_default_fonts(
    conf_d_aliases: dict[str, dict[str, Any]],
    local_aliases: dict[str, dict[str, Any]],
) -> FontconfigDefaultFonts | None:
    defaults = FontconfigDefaultFonts()
    populated = False

    for xml_family, attr_name in DEFAULT_FONT_FAMILIES.items():
        # local.conf (priority 51) overrides conf.d generic family preferences.
        source = local_aliases.get(xml_family) or conf_d_aliases.get(xml_family)
        if not isinstance(source, dict):
            continue
        prefer = source.get("prefer")
        if isinstance(prefer, list) and prefer:
            setattr(defaults, attr_name, list(prefer))
            populated = True

    return defaults if populated else None


def _build_custom_aliases(
    local_aliases: dict[str, dict[str, Any]],
) -> dict[str, FontconfigAliasesEntry]:
    result: dict[str, FontconfigAliasesEntry] = {}
    for family, entry in local_aliases.items():
        if family in DEFAULT_FONT_FAMILIES or not isinstance(entry, dict):
            continue
        alias_mod = FontconfigAliasesEntry()
        populated = False
        for field in ("prefer", "accept", "default"):
            values = entry.get(field)
            if isinstance(values, list) and values:
                setattr(alias_mod, field, list(values))
                populated = True
        if not populated:
            continue
        binding = entry.get("binding")
        if isinstance(binding, str) and binding in BINDING_VALUES:
            alias_mod.binding = binding
        result[family] = alias_mod
    return result


def _read_user_conf_d(context: SystemContext, reader: ConfigReader) -> dict[str, Any]:
    # Distros populate /etc/fonts/conf.d with symlinks into /usr/share/fontconfig/;
    # skip those vendor defaults so stock fallback font lists are not echoed.
    files: list[str] = []
    for path in context.list_files(CONF_D_DIR, suffix=".conf"):
        if context.is_symlink(path):
            target = context.readlink(path, recursive=True)
            if target and target.startswith(VENDOR_FONTCONFIG_PREFIXES):
                continue
        files.append(path)
    if not files:
        return {}
    return reader.read_merge_configs_from_paths_list(files)


@fontconfig.scanner()
def scan(context: SystemContext) -> Fontconfig | None:
    has_conf_d = context.path_exists(CONF_D_DIR)
    has_local = context.path_exists(LOCAL_CONF_PATH)
    if not has_conf_d and not has_local:
        return None

    # Keep normalize=False so numeric font names (e.g. "3270") stay strings.
    reader = ConfigReader(context, parse_fontconfig, normalize=False, suffix=".conf")
    conf_d_data = _read_user_conf_d(context, reader) if has_conf_d else {}
    local_data = reader.read_config(LOCAL_CONF_PATH) if has_local else {}

    edits: dict[str, Any] = {
        **conf_d_data.get("edits", {}),
        **local_data.get("edits", {}),
    }
    reject_patterns: list[dict[str, Any]] = [
        *conf_d_data.get("reject_patterns", []),
        *local_data.get("reject_patterns", []),
    ]

    mod = Fontconfig()
    has_settings = False

    if isinstance(edits.get("antialias"), bool):
        mod.antialias = edits["antialias"]
        has_settings = True

    hinting = FontconfigHinting()
    has_hinting = False
    if isinstance(edits.get("hinting"), bool):
        hinting.enable = edits["hinting"]
        has_hinting = True
    if isinstance(edits.get("autohint"), bool):
        hinting.autohint = edits["autohint"]
        has_hinting = True
    hintstyle = edits.get("hintstyle")
    if isinstance(hintstyle, str) and hintstyle.lower() in HINTSTYLE_MAP:
        hinting.style = HINTSTYLE_MAP[hintstyle.lower()]
        has_hinting = True
    if has_hinting:
        mod.hinting = hinting
        has_settings = True

    rgba = edits.get("rgba")
    if isinstance(rgba, str) and rgba.lower() in RGBA_VALUES:
        mod.subpixel_rgba = rgba.lower()
        has_settings = True

    lcdfilter = edits.get("lcdfilter")
    if isinstance(lcdfilter, str) and lcdfilter.lower() in LCDFILTER_MAP:
        mod.subpixel_lcdfilter = LCDFILTER_MAP[lcdfilter.lower()]
        has_settings = True

    if isinstance(edits.get("embeddedbitmap"), bool):
        mod.useEmbeddedBitmaps = edits["embeddedbitmap"]
        has_settings = True

    if any(pat.get("scalable") is False for pat in reject_patterns):
        mod.allowBitmaps = False
        has_settings = True

    default_fonts = _build_default_fonts(
        conf_d_data.get("aliases", {}),
        local_data.get("aliases", {}),
    )
    if default_fonts is not None:
        mod.defaultFonts = default_fonts
        has_settings = True

    custom_aliases = _build_custom_aliases(local_data.get("aliases", {}))
    if custom_aliases:
        mod.aliases = custom_aliases
        has_settings = True

    if not has_settings:
        return None

    mod.enable = True
    return mod
