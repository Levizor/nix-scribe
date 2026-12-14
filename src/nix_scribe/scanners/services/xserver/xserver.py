import logging
import re
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.xorg import (
    normalize_xorg_identifier,
    parse_xorg_conf,
    parse_xserverrc,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.xserver import Xserver, XserverXkb

logger = logging.getLogger(__name__)

xserver = Scanner("services.xserver", phase=ScannerPhase.NORMAL)

XORG_BINARY_PATHS = [
    "/usr/lib/xorg/Xorg",
    "/usr/libexec/Xorg",
    "/usr/lib/Xorg",
]
XORG_CONFIG_PATHS = [
    "/etc/X11/xorg.conf",
    "/etc/X11/xorg.conf.d",
]
XSERVERRC_PATHS = ["/etc/X11/xinit/xserverrc"]
VCONSOLE_CONF_PATHS = ["/etc/vconsole.conf"]
KEYBOARD_CONF_PATHS = ["/etc/default/keyboard"]

DEFAULT_XKB_LAYOUT = "us"
DEFAULT_XKB_MODEL = "pc104"
DEFAULT_XKB_OPTIONS = "terminate:ctrl_alt_bksp"

XKB_KV_MAP = {
    "XKBLAYOUT": "layout",
    "XKBVARIANT": "variant",
    "XKBMODEL": "model",
    "XKBOPTIONS": "options",
}
XKB_OPTION_MAP = {
    "xkblayout": "layout",
    "xkbvariant": "variant",
    "xkbmodel": "model",
    "xkboptions": "options",
}

DEVICE_MATCH_KEYWORDS = frozenset(
    {
        "matchproduct",
        "matchvendor",
        "matchdevicepath",
        "matchos",
        "matchpnpid",
        "matchusbid",
        "matchdriver",
        "matchtag",
        "matchlayout",
        "matchispointer",
        "matchistouchpad",
        "matchistouchscreen",
        "matchisjoystick",
        "matchistablet",
        "matchistabletpad",
    }
)
DEVICE_SKIP_ENTRIES = frozenset(
    {
        "identifier",
        "driver",
        "busid",
        "vendorname",
        "boardname",
        "card",
    }
)

_DPI_RE = re.compile(r"^\s*(\d+)(?:\s*[xX\s]\s*(\d+))?\s*$")


def _parse_xorg_bool(value: str | None) -> bool | None:
    if value is None:
        return True
    normalized = value.strip().lower()
    if normalized in ("1", "on", "true", "yes"):
        return True
    if normalized in ("0", "off", "false", "no"):
        return False
    return None


def _parse_positive_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value.strip())
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def _parse_dpi(value: str | None) -> int | None:
    if value is None:
        return None
    match = _DPI_RE.match(value)
    if not match:
        return None
    x_dpi = int(match.group(1))
    y_raw = match.group(2)
    if y_raw is not None and int(y_raw) != x_dpi:
        return None
    return x_dpi if x_dpi > 0 else None


def _has_xorg_server(context: SystemContext) -> bool:
    if context.find_executable_path("Xorg") is not None:
        return True
    return any(context.is_file(path) for path in XORG_BINARY_PATHS)


def _is_global_keyboard_input_class(section: dict[str, Any]) -> bool:
    if normalize_xorg_identifier(section["type"]) != "inputclass":
        return False

    has_match_is_keyboard = False
    for entry in section["entries"]:
        kw = normalize_xorg_identifier(entry["keyword"])
        if kw in DEVICE_MATCH_KEYWORDS:
            return False
        if kw == "matchiskeyboard":
            val = _parse_xorg_bool(entry["args"][0] if entry["args"] else None)
            if val is not True:
                return False
            has_match_is_keyboard = True

    has_xkb_option = any(
        normalize_xorg_identifier(opt["name"]) in XKB_OPTION_MAP
        for opt in section["options"]
    )
    return has_match_is_keyboard or has_xkb_option


def _extract_kv_xkb(data: dict[str, Any], xkb_values: dict[str, str]) -> None:
    for kv_key, field_name in XKB_KV_MAP.items():
        raw = data.get(kv_key)
        if raw is None:
            continue
        val = str(raw).strip()
        if val:
            xkb_values[field_name] = val


def _extract_section_xkb(section: dict[str, Any], xkb_values: dict[str, str]) -> None:
    for opt in section["options"]:
        field_name = XKB_OPTION_MAP.get(normalize_xorg_identifier(opt["name"]))
        if field_name is None or opt["value"] is None:
            continue
        val = opt["value"].strip()
        if val:
            xkb_values[field_name] = val


def _build_xkb(xkb_values: dict[str, str]) -> XserverXkb | None:
    xkb = XserverXkb()
    layout = xkb_values.get("layout", "")
    variant = xkb_values.get("variant", "")
    model = xkb_values.get("model", "")
    options = xkb_values.get("options", "")

    if layout and layout != DEFAULT_XKB_LAYOUT:
        xkb.layout = layout
    if variant:
        xkb.variant = variant
    if model and model != DEFAULT_XKB_MODEL:
        xkb.model = model
    if options and options != DEFAULT_XKB_OPTIONS:
        xkb.options = options

    return xkb if xkb.configured_fields() else None


def _parse_xserverrc_flags(args: list[str]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token == "-dpi" and idx + 1 < len(args):
            dpi = _parse_positive_int(args[idx + 1])
            if dpi is not None:
                parsed["dpi"] = dpi
            idx += 2
            continue
        if token == "-ardelay" and idx + 1 < len(args):
            delay = _parse_positive_int(args[idx + 1])
            if delay is not None:
                parsed["autoRepeatDelay"] = delay
            idx += 2
            continue
        if token == "-arinterval" and idx + 1 < len(args):
            interval = _parse_positive_int(args[idx + 1])
            if interval is not None:
                parsed["autoRepeatInterval"] = interval
            idx += 2
            continue
        if token == "-listen" and idx + 1 < len(args):
            if args[idx + 1].lower() == "tcp":
                parsed["enableTCP"] = True
            idx += 2
            continue
        if token == "-nolisten" and idx + 1 < len(args):
            if args[idx + 1].lower() == "tcp":
                parsed["enableTCP"] = False
            idx += 2
            continue
        idx += 1
    return parsed


@xserver.scanner()
def scan(context: SystemContext) -> Xserver | None:
    has_xorg = _has_xorg_server(context)

    xorg_reader = ConfigReader(
        context, parse_xorg_conf, normalize=False, suffix=".conf"
    )
    xorg_config = xorg_reader.read_merge_configs_from_paths_list(XORG_CONFIG_PATHS)
    sections: list[dict[str, Any]] = xorg_config.get("sections", [])

    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    vconsole = kv_reader.read_merge_configs_from_paths_list(VCONSOLE_CONF_PATHS)
    keyboard = kv_reader.read_merge_configs_from_paths_list(KEYBOARD_CONF_PATHS)

    xkb_values: dict[str, str] = {}
    _extract_kv_xkb(vconsole, xkb_values)
    _extract_kv_xkb(keyboard, xkb_values)
    for section in sections:
        if _is_global_keyboard_input_class(section):
            _extract_section_xkb(section, xkb_values)

    xkb = _build_xkb(xkb_values)

    if not has_xorg and xkb is None:
        return None

    mod = Xserver()
    if xkb is not None:
        mod.xkb = xkb

    if not has_xorg:
        return mod

    mod.enable = True

    dpi: int | None = None
    enable_ctrl_alt_backspace = False
    enable_tear_free = False
    default_depth: int | None = None
    server_flags_lines: list[str] = []
    device_section_blocks: list[list[str]] = []
    monitor_section_blocks: list[list[str]] = []
    input_class_sections: list[str] = []

    for section in sections:
        sec_type = normalize_xorg_identifier(section["type"])

        if sec_type == "serverflags":
            for entry in section["entries"]:
                server_flags_lines.append(entry["raw"])
            for opt in section["options"]:
                opt_norm = normalize_xorg_identifier(opt["name"])
                if opt_norm == "dontzap":
                    val = _parse_xorg_bool(opt["value"])
                    if val is False:
                        enable_ctrl_alt_backspace = True
                    elif val is True:
                        enable_ctrl_alt_backspace = False
                    continue
                if opt_norm == "nodontzap":
                    val = _parse_xorg_bool(opt["value"])
                    if val is True:
                        enable_ctrl_alt_backspace = True
                    elif val is False:
                        enable_ctrl_alt_backspace = False
                    continue
                if (
                    opt_norm == "allowmouseopenfail"
                    and _parse_xorg_bool(opt["value"]) is True
                ):
                    continue
                server_flags_lines.append(opt["raw"])

        elif sec_type == "device":
            lines: list[str] = []
            for entry in section["entries"]:
                if normalize_xorg_identifier(entry["keyword"]) in DEVICE_SKIP_ENTRIES:
                    continue
                lines.append(entry["raw"])
            for opt in section["options"]:
                opt_norm = normalize_xorg_identifier(opt["name"])
                if opt_norm == "tearfree":
                    val = _parse_xorg_bool(opt["value"])
                    if val is True:
                        enable_tear_free = True
                        continue
                if opt_norm == "dpi":
                    parsed_dpi = _parse_dpi(opt["value"])
                    if parsed_dpi is not None:
                        dpi = parsed_dpi
                        continue
                lines.append(opt["raw"])
            device_section_blocks.append(lines)

        elif sec_type == "monitor":
            lines = []
            for entry in section["entries"]:
                if normalize_xorg_identifier(entry["keyword"]) == "identifier":
                    continue
                lines.append(entry["raw"])
            for opt in section["options"]:
                if normalize_xorg_identifier(opt["name"]) == "dpi":
                    parsed_dpi = _parse_dpi(opt["value"])
                    if parsed_dpi is not None:
                        dpi = parsed_dpi
                        continue
                lines.append(opt["raw"])
            monitor_section_blocks.append(lines)

        elif sec_type == "screen":
            for entry in section["entries"]:
                if (
                    normalize_xorg_identifier(entry["keyword"]) == "defaultdepth"
                    and entry["args"]
                ):
                    depth = _parse_positive_int(entry["args"][0])
                    if depth is not None:
                        default_depth = depth

        elif sec_type == "inputclass":
            if _is_global_keyboard_input_class(section):
                remaining_options = [
                    opt
                    for opt in section["options"]
                    if normalize_xorg_identifier(opt["name"]) not in XKB_OPTION_MAP
                ]
                if remaining_options:
                    body = [entry["raw"] for entry in section["entries"]]
                    body.extend(opt["raw"] for opt in remaining_options)
                    input_class_sections.append("\n".join(body))
            elif section["raw_lines"]:
                input_class_sections.append("\n".join(section["raw_lines"]))

    xserverrc_reader = ConfigReader(context, parse_xserverrc, normalize=False)
    xserverrc = xserverrc_reader.read_merge_configs_from_paths_list(XSERVERRC_PATHS)
    xserverrc_flags = _parse_xserverrc_flags(xserverrc.get("args", []))

    if "dpi" in xserverrc_flags:
        dpi = xserverrc_flags["dpi"]

    if dpi is not None:
        mod.dpi = dpi
    if "autoRepeatDelay" in xserverrc_flags:
        mod.autoRepeatDelay = xserverrc_flags["autoRepeatDelay"]
    if "autoRepeatInterval" in xserverrc_flags:
        mod.autoRepeatInterval = xserverrc_flags["autoRepeatInterval"]
    if xserverrc_flags.get("enableTCP") is True:
        mod.enableTCP = True
    if enable_ctrl_alt_backspace:
        mod.enableCtrlAltBackspace = True
    if enable_tear_free:
        mod.enableTearFree = True
    if default_depth is not None:
        mod.defaultDepth = default_depth
    if server_flags_lines:
        mod.serverFlagsSection = "\n".join(server_flags_lines)
    if len(device_section_blocks) == 1 and device_section_blocks[0]:
        mod.deviceSection = "\n".join(device_section_blocks[0])
    if len(monitor_section_blocks) == 1 and monitor_section_blocks[0]:
        mod.monitorSection = "\n".join(monitor_section_blocks[0])
    if input_class_sections:
        mod.inputClassSections = input_class_sections

    return mod
