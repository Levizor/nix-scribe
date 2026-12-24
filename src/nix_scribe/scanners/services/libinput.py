"""Scan Xorg libinput pointer and touchpad settings.

Reads `/etc/X11/xorg.conf` and `/etc/X11/xorg.conf.d/*.conf` for global `InputClass`
sections using the `libinput` driver (`MatchIsPointer` -> `mouse`, `MatchIsTouchpad`
-> `touchpad`). Skips vendor default stubs without options and device-scoped blocks
(such as `MatchProduct` or `MatchVendor`), and omits raw `additionalOptions` splicing.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.xorg import (
    normalize_xorg_identifier,
    parse_xorg_bool,
    parse_xorg_conf,
    parse_xorg_int,
    parse_xorg_number,
    parse_xorg_number_list,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.libinput import (
    Libinput,
    LibinputMouse,
    LibinputTouchpad,
)

libinput = Scanner("services.libinput", phase=ScannerPhase.NORMAL)

XORG_CONFIG_PATHS = ["/etc/X11/xorg.conf", "/etc/X11/xorg.conf.d"]
DEFAULT_EVENT_GLOB = "/dev/input/event*"

BOOL_OPTIONS = {
    "disablewhiletyping": "disableWhileTyping",
    "horizontalscrolling": "horizontalScrolling",
    "lefthanded": "leftHanded",
    "middleemulation": "middleEmulation",
    "naturalscrolling": "naturalScrolling",
    "tapping": "tapping",
    "tappingdraglock": "tappingDragLock",
}

ENUM_OPTIONS = {
    "accelprofile": ("accelProfile", frozenset({"flat", "adaptive", "custom"})),
    "clickmethod": ("clickMethod", frozenset({"none", "buttonareas", "clickfinger"})),
    "scrollmethod": (
        "scrollMethod",
        frozenset({"twofinger", "edge", "button", "none"}),
    ),
    "sendeventsmode": (
        "sendEventsMode",
        frozenset({"disabled", "enabled", "disabled-on-external-mouse"}),
    ),
    "tappingbuttonmap": ("tappingButtonMap", frozenset({"lrm", "lmr"})),
}

STRING_OPTIONS = {
    "accelspeed": "accelSpeed",
    "buttonmapping": "buttonMapping",
    "calibrationmatrix": "calibrationMatrix",
    "transformationmatrix": "transformationMatrix",
}

INT_OPTIONS = {
    "scrollbutton": "scrollButton",
}

NUMBER_OPTIONS = {
    "accelstepfallback": "accelStepFallback",
    "accelstepmotion": "accelStepMotion",
    "accelstepscroll": "accelStepScroll",
}

NUMBER_LIST_OPTIONS = {
    "accelpointsfallback": "accelPointsFallback",
    "accelpointsmotion": "accelPointsMotion",
    "accelpointsscroll": "accelPointsScroll",
}


def _classify_input_class(section: dict[str, Any]) -> tuple[list[str], str | None]:
    if normalize_xorg_identifier(section["type"]) != "inputclass":
        return ([], None)

    has_libinput = False
    is_pointer = False
    is_touchpad = False
    device_path: str | None = None

    for entry in section["entries"]:
        kw = normalize_xorg_identifier(entry["keyword"])
        arg = entry["args"][0] if entry["args"] else None

        if kw in ("driver", "matchdriver"):
            if arg is None or arg.strip().lower() != "libinput":
                return ([], None)
            has_libinput = True
        elif kw == "matchispointer":
            val = parse_xorg_bool(arg)
            if val is None:
                return ([], None)
            is_pointer = val
        elif kw == "matchistouchpad":
            val = parse_xorg_bool(arg)
            if val is None:
                return ([], None)
            is_touchpad = val
        elif kw == "matchdevicepath":
            if arg and (cleaned := arg.strip()) and cleaned != DEFAULT_EVENT_GLOB:
                device_path = cleaned
        elif kw.startswith("match"):
            # Skip device-scoped InputClass blocks (e.g. MatchProduct); NixOS libinput options apply globally by class.
            return ([], None)

    if not has_libinput:
        return ([], None)

    targets: list[str] = []
    if is_pointer:
        targets.append("mouse")
    if is_touchpad:
        targets.append("touchpad")
    return (targets, device_path)


def _apply_options(
    target: LibinputMouse | LibinputTouchpad,
    options: list[dict[str, Any]],
    device_path: str | None,
) -> None:
    applied = False

    for opt in options:
        opt_norm = normalize_xorg_identifier(opt["name"])
        raw_val = opt["value"]

        if opt_norm in BOOL_OPTIONS:
            if (val := parse_xorg_bool(raw_val)) is not None:
                setattr(target, BOOL_OPTIONS[opt_norm], val)
                applied = True
        elif opt_norm.startswith("no") and opt_norm[2:] in BOOL_OPTIONS:
            if (val := parse_xorg_bool(raw_val)) is not None:
                setattr(target, BOOL_OPTIONS[opt_norm[2:]], not val)
                applied = True
        elif opt_norm in ENUM_OPTIONS:
            attr, allowed = ENUM_OPTIONS[opt_norm]
            if raw_val is not None and (val := raw_val.strip().lower()) in allowed:
                setattr(target, attr, val)
                applied = True
        elif opt_norm in STRING_OPTIONS:
            if raw_val is not None and (val := raw_val.strip()):
                setattr(target, STRING_OPTIONS[opt_norm], val)
                applied = True
        elif opt_norm in INT_OPTIONS:
            if (val := parse_xorg_int(raw_val)) is not None:
                setattr(target, INT_OPTIONS[opt_norm], val)
                applied = True
        elif opt_norm in NUMBER_OPTIONS:
            if (val := parse_xorg_number(raw_val)) is not None:
                setattr(target, NUMBER_OPTIONS[opt_norm], val)
                applied = True
        elif opt_norm in NUMBER_LIST_OPTIONS:
            if (val := parse_xorg_number_list(raw_val)) is not None:
                setattr(target, NUMBER_LIST_OPTIONS[opt_norm], val)
                applied = True

    if applied and device_path is not None:
        target.dev = device_path


@libinput.scanner()
def scan(context: SystemContext) -> Libinput | None:
    sections = (
        ConfigReader(context, parse_xorg_conf, normalize=False, suffix=".conf")
        .read_merge_configs_from_paths_list(XORG_CONFIG_PATHS)
        .get("sections", [])
    )

    mouse = LibinputMouse()
    touchpad = LibinputTouchpad()

    for section in sections:
        targets, device_path = _classify_input_class(section)
        if "mouse" in targets:
            _apply_options(mouse, section["options"], device_path)
        if "touchpad" in targets:
            _apply_options(touchpad, section["options"], device_path)

    has_mouse = bool(mouse.configured_fields())
    has_touchpad = bool(touchpad.configured_fields())
    if not has_mouse and not has_touchpad:
        return None

    mod = Libinput(enable=True)
    if has_mouse:
        mod.mouse = mouse
    if has_touchpad:
        mod.touchpad = touchpad
    return mod
