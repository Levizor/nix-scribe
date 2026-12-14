"""Scan Xorg server settings and system XKB keyboard layouts.

Checks distro Xorg binary paths (Ubuntu/Debian `/usr/lib/xorg`, Fedora `/usr/libexec`,
Arch `/usr/lib`), `/etc/X11/xorg.conf{,.d}`, `xserverrc`, `/etc/vconsole.conf`, and
Debian/Ubuntu `/etc/default/keyboard`. Emits `services.xserver.xkb` even without Xorg
because NixOS shares XKB options with Wayland compositors.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.xorg import (
    normalize_xorg_identifier,
    parse_xorg_bool,
    parse_xorg_conf,
    parse_xorg_dpi,
    parse_xorg_int,
    parse_xserverrc,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.xserver import Xserver, XserverXkb

xserver = Scanner("services.xserver", phase=ScannerPhase.NORMAL)

XORG_BINARY_PATHS = ["/usr/lib/xorg/Xorg", "/usr/libexec/Xorg", "/usr/lib/Xorg"]
XORG_CONFIG_PATHS = ["/etc/X11/xorg.conf", "/etc/X11/xorg.conf.d"]
XSERVERRC_PATHS = ["/etc/X11/xinit/xserverrc"]
XKB_KV_PATHS = ["/etc/vconsole.conf", "/etc/default/keyboard"]

XKB_FIELDS = {
    "xkblayout": ("layout", "us"),
    "xkbvariant": ("variant", ""),
    "xkbmodel": ("model", "pc104"),
    "xkboptions": ("options", "terminate:ctrl_alt_bksp"),
}
XSERVERRC_FIELD_MAP = {
    "dpi": "dpi",
    "ardelay": "autoRepeatDelay",
    "arinterval": "autoRepeatInterval",
}


def _is_global_keyboard_input_class(section: dict[str, Any]) -> bool:
    if normalize_xorg_identifier(section["type"]) != "inputclass":
        return False
    has_match_is_keyboard = False
    for entry in section["entries"]:
        kw = normalize_xorg_identifier(entry["keyword"])
        if kw == "matchiskeyboard":
            if parse_xorg_bool(entry["args"][0] if entry["args"] else None) is not True:
                return False
            has_match_is_keyboard = True
        elif kw.startswith("match"):
            # Skip device-scoped InputClass blocks (e.g. MatchProduct); only global keyboard layouts map to xserver.xkb.
            return False
    return has_match_is_keyboard or any(
        normalize_xorg_identifier(opt["name"]) in XKB_FIELDS
        for opt in section["options"]
    )


def _collect_xkb(
    context: SystemContext, sections: list[dict[str, Any]]
) -> XserverXkb | None:
    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    xkb_values: dict[str, str] = {}

    for path in XKB_KV_PATHS:
        data = kv_reader.read_merge_configs_from_paths_list([path])
        for key, (field, _) in XKB_FIELDS.items():
            if (raw := data.get(key.upper())) is not None and (val := str(raw).strip()):
                xkb_values[field] = val

    for section in sections:
        if not _is_global_keyboard_input_class(section):
            continue
        for opt in section["options"]:
            spec = XKB_FIELDS.get(normalize_xorg_identifier(opt["name"]))
            if spec and opt["value"] is not None and (val := opt["value"].strip()):
                xkb_values[spec[0]] = val

    xkb = XserverXkb()
    for field, default in XKB_FIELDS.values():
        if (val := xkb_values.get(field, "")) and val != default:
            setattr(xkb, field, val)
    return xkb if xkb.configured_fields() else None


def _apply_xorg_sections(mod: Xserver, sections: list[dict[str, Any]]) -> None:
    ctrl_alt_backspace = False
    tear_free = False

    for section in sections:
        sec_type = normalize_xorg_identifier(section["type"])
        if sec_type in ("serverflags", "device", "monitor"):
            for opt in section["options"]:
                opt_norm = normalize_xorg_identifier(opt["name"])
                if sec_type == "serverflags" and opt_norm in ("dontzap", "nodontzap"):
                    if (val := parse_xorg_bool(opt["value"])) is not None:
                        ctrl_alt_backspace = (not val) if opt_norm == "dontzap" else val
                elif sec_type == "device" and opt_norm == "tearfree":
                    if (val := parse_xorg_bool(opt["value"])) is not None:
                        tear_free = val
                elif sec_type != "serverflags" and opt_norm == "dpi":
                    dpi = parse_xorg_dpi(opt["value"])
                    # NixOS services.xserver.dpi accepts a single integer, so non-square XxY DPI cannot be represented.
                    if dpi is not None and dpi[0] == dpi[1] and dpi[0] > 0:
                        mod.dpi = dpi[0]
        elif sec_type == "screen":
            for entry in section["entries"]:
                kw = normalize_xorg_identifier(entry["keyword"])
                if kw == "defaultdepth" and entry["args"]:
                    depth = parse_xorg_int(entry["args"][0])
                    if depth is not None and depth > 0:
                        mod.defaultDepth = depth

    if ctrl_alt_backspace:
        mod.enableCtrlAltBackspace = True
    if tear_free:
        mod.enableTearFree = True


@xserver.scanner()
def scan(context: SystemContext) -> Xserver | None:
    has_xorg = context.find_executable_path("Xorg") is not None or any(
        context.is_file(path) for path in XORG_BINARY_PATHS
    )
    sections = (
        ConfigReader(context, parse_xorg_conf, normalize=False, suffix=".conf")
        .read_merge_configs_from_paths_list(XORG_CONFIG_PATHS)
        .get("sections", [])
    )

    xkb = _collect_xkb(context, sections)
    if not has_xorg and xkb is None:
        return None

    mod = Xserver()
    if xkb is not None:
        mod.xkb = xkb
    if not has_xorg:
        # Keep xkb config without enabling Xorg so Wayland-only systems retain keyboard layout settings.
        return mod

    mod.enable = True
    _apply_xorg_sections(mod, sections)

    xserverrc = ConfigReader(
        context, parse_xserverrc, normalize=False
    ).read_merge_configs_from_paths_list(XSERVERRC_PATHS)
    for src, attr in XSERVERRC_FIELD_MAP.items():
        if src in xserverrc:
            setattr(mod, attr, xserverrc[src])
    if xserverrc.get("listen_tcp") is True:
        mod.enableTCP = True

    return mod
