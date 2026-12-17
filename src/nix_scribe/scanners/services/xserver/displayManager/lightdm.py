"""Scan LightDM display manager and active greeter configuration.

Reads systemd enablement (`lightdm.service` / `display-manager.service` alias),
LightDM seat config in upstream precedence order (`/usr/share/lightdm/lightdm.conf.d`,
`/etc/lightdm/lightdm.conf.d`, `/etc/lightdm/lightdm.conf`), and the active greeter's
INI config (GTK, Slick, or Mini). Skips `extraConfig`/`extraSeatDefaults` to avoid
leaking distro-specific wrapper paths and skips image-path backgrounds because NixOS
`lightdm.background` only accepts `#RRGGBB` strings or Nix store paths.
"""

import re
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.displayManager.lightdm import (
    Lightdm,
    LightdmGreeters,
    LightdmGreetersGtk,
    LightdmGreetersGtkCursorTheme,
    LightdmGreetersMini,
    LightdmGreetersSlick,
    LightdmGreetersSlickCursorTheme,
)

lightdm = Scanner("services.xserver.displayManager.lightdm", phase=ScannerPhase.NORMAL)

# LightDM evaluates vendor drop-ins, then admin drop-ins, then /etc/lightdm/lightdm.conf last.
LIGHTDM_CONFIG_PATHS = [
    "/usr/share/lightdm/lightdm.conf.d",
    "/etc/lightdm/lightdm.conf.d",
    "/etc/lightdm/lightdm.conf",
]
GTK_GREETER_CONFIG_PATHS = [
    "/etc/lightdm/lightdm-gtk-greeter.conf",
    "/etc/lightdm/lightdm-gtk-greeter.conf.d",
]
SLICK_GREETER_CONFIG_PATHS = ["/etc/lightdm/slick-greeter.conf"]
MINI_GREETER_CONFIG_PATHS = ["/etc/lightdm/lightdm-mini-greeter.conf"]

GREETER_SESSION_MAP = {
    "lightdm-gtk-greeter": "gtk",
    "slick-greeter": "slick",
    "lightdm-slick-greeter": "slick",
    "lightdm-mini-greeter": "mini",
}

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _extract_hex_color(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().strip("\"'")
    return cleaned if HEX_COLOR_RE.match(cleaned) else None


def _parse_int(raw: Any, *, minimum: int = 0) -> int | None:
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None
    return value if value >= minimum else None


def _detect_greeter(context: SystemContext, seat: dict[str, Any]) -> str | None:
    session = str(seat.get("greeter-session", "")).strip()
    if session:
        return GREETER_SESSION_MAP.get(session)

    # NixOS enables only one LightDM greeter at a time; fall back to installed greeter artifacts.
    if context.is_file(
        "/etc/lightdm/lightdm-gtk-greeter.conf"
    ) or context.find_executable_path("lightdm-gtk-greeter"):
        return "gtk"
    if context.is_file(
        "/etc/lightdm/slick-greeter.conf"
    ) or context.find_executable_path("slick-greeter"):
        return "slick"
    if context.is_file(
        "/etc/lightdm/lightdm-mini-greeter.conf"
    ) or context.find_executable_path("lightdm-mini-greeter"):
        return "mini"
    return None


def _populate_gtk_greeter(
    reader: ConfigReader, mod: Lightdm
) -> LightdmGreetersGtk | None:
    mod.claim("lightdm-gtk-greeter")
    section = reader.read_merge_configs_from_paths_list(GTK_GREETER_CONFIG_PATHS).get(
        "greeter", {}
    )
    if not section:
        return None

    if bg := _extract_hex_color(section.get("background")):
        mod.background = bg

    gtk = LightdmGreetersGtk()
    if theme := str(section.get("theme-name", "")).strip():
        gtk.theme_name = theme
    if icon_theme := str(section.get("icon-theme-name", "")).strip():
        gtk.iconTheme_name = icon_theme

    cursor = LightdmGreetersGtkCursorTheme()
    if cursor_name := str(section.get("cursor-theme-name", "")).strip():
        cursor.name = cursor_name
    if (
        cursor_size := _parse_int(section.get("cursor-theme-size"), minimum=1)
    ) is not None:
        cursor.size = cursor_size
    if cursor.configured_fields():
        gtk.cursorTheme = cursor

    if clock_format := str(section.get("clock-format", "")).strip():
        gtk.clock_format = clock_format
    if raw_indicators := str(section.get("indicators", "")).strip():
        indicators = [
            item.strip() for item in raw_indicators.split(";") if item.strip()
        ]
        if indicators:
            gtk.indicators = indicators

    return gtk if gtk.configured_fields() else None


def _populate_slick_greeter(reader: ConfigReader, mod: Lightdm) -> LightdmGreetersSlick:
    mod.claim("lightdm-slick-greeter")
    section = reader.read_merge_configs_from_paths_list(SLICK_GREETER_CONFIG_PATHS).get(
        "Greeter", {}
    )

    if bg := _extract_hex_color(
        section.get("background") or section.get("background-color")
    ):
        mod.background = bg

    slick = LightdmGreetersSlick(enable=True)
    if theme := str(section.get("theme-name", "")).strip():
        slick.theme_name = theme
    if icon_theme := str(section.get("icon-theme-name", "")).strip():
        slick.iconTheme_name = icon_theme
    if font_name := str(section.get("font-name", "")).strip():
        slick.font_name = font_name

    cursor = LightdmGreetersSlickCursorTheme()
    if cursor_name := str(section.get("cursor-theme-name", "")).strip():
        cursor.name = cursor_name
    if (
        cursor_size := _parse_int(section.get("cursor-theme-size"), minimum=1)
    ) is not None:
        cursor.size = cursor_size
    if cursor.configured_fields():
        slick.cursorTheme = cursor

    if (draw_user_bg := parse_bool(section.get("draw-user-backgrounds"))) is not None:
        slick.draw_user_backgrounds = draw_user_bg

    return slick


def _populate_mini_greeter(reader: ConfigReader, mod: Lightdm) -> LightdmGreetersMini:
    mod.claim("lightdm-mini-greeter")
    cfg = reader.read_merge_configs_from_paths_list(MINI_GREETER_CONFIG_PATHS)

    if bg := _extract_hex_color(cfg.get("greeter-theme", {}).get("background-color")):
        mod.background = bg

    mini = LightdmGreetersMini(enable=True)
    if user := str(cfg.get("greeter", {}).get("user", "")).strip():
        mini.user = user
    return mini


@lightdm.scanner()
def scan(context: SystemContext) -> Lightdm | None:
    if not context.systemctl.is_enabled("lightdm"):
        return None

    reader = ConfigReader(context, parse_ini, normalize=False, suffix=".conf")
    config = reader.read_merge_configs_from_paths_list(LIGHTDM_CONFIG_PATHS)

    # Modern LightDM uses [Seat:*], which overrides legacy [SeatDefaults].
    seat = {**config.get("SeatDefaults", {}), **config.get("Seat:*", {})}

    mod = Lightdm(enable=True)
    if (
        timeout := _parse_int(seat.get("autologin-user-timeout"), minimum=0)
    ) is not None:
        mod.autoLogin_timeout = timeout

    greeter = _detect_greeter(context, seat)
    greeters = LightdmGreeters()
    if greeter == "gtk":
        if gtk := _populate_gtk_greeter(reader, mod):
            greeters.gtk = gtk
    elif greeter == "slick":
        greeters.slick = _populate_slick_greeter(reader, mod)
    elif greeter == "mini":
        greeters.mini = _populate_mini_greeter(reader, mod)

    if greeters.configured_fields():
        mod.greeters = greeters

    return mod
