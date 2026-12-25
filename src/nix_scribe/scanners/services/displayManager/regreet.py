"""Scan ReGreet GTK4 greeter config from `/etc/greetd/regreet.{toml,css}` and `config.toml`.

Activates only when `greetd.service` is enabled and ReGreet is referenced in
`/etc/greetd/config.toml` or configured under `/etc/greetd/regreet.{toml,css}`. Lifts
`[GTK]` theme and font keys into typed NixOS options because NixOS defines those keys
unconditionally in `services.displayManager.regreet.settings.GTK`.
"""

import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.greetd import (
    command_mentions_binary,
    parse_cage_regreet_args,
    parse_gtk_font,
)
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.displayManager.regreet import (
    Regreet,
    RegreetFont,
)

logger = logging.getLogger(__name__)

regreet = Scanner("services.displayManager.regreet", phase=ScannerPhase.NORMAL)

GREETD_UNIT = "greetd.service"
GREETD_CONFIG_PATHS = ["/etc/greetd/config.toml"]
REGREET_CONFIG_PATH = "/etc/greetd/regreet.toml"
REGREET_CSS_PATH = "/etc/greetd/regreet.css"


def _extract_default_command(greetd_cfg: dict[str, Any]) -> str:
    default_session = greetd_cfg.get("default_session")
    if isinstance(default_session, dict):
        cmd = default_session.get("command")
        if isinstance(cmd, str):
            return cmd.strip()
    return ""


@regreet.scanner()
def scan(context: SystemContext) -> Regreet | None:
    if not context.systemctl.is_enabled(GREETD_UNIT):
        return None

    reader = ConfigReader(context, parse_toml, normalize=False)
    greetd_cfg = reader.read_merge_configs_from_paths_list(GREETD_CONFIG_PATHS)
    default_cmd = _extract_default_command(greetd_cfg)

    has_regreet_files = context.is_file(REGREET_CONFIG_PATH) or context.is_file(
        REGREET_CSS_PATH
    )
    if not command_mentions_binary(default_cmd, "regreet") and not has_regreet_files:
        return None

    mod = Regreet(enable=True)

    cage_args = parse_cage_regreet_args(default_cmd)
    if cage_args:
        mod.cageArgs = cage_args

    settings: dict[str, Any] = (
        reader.read_config(REGREET_CONFIG_PATH)
        if context.is_file(REGREET_CONFIG_PATH)
        else {}
    )

    # NixOS sets settings.GTK.{theme,icon_theme,cursor_theme,font}_name without mkDefault.
    gtk = settings.get("GTK")
    if isinstance(gtk, dict):
        theme_name = gtk.pop("theme_name", None)
        if isinstance(theme_name, str) and theme_name.strip():
            mod.theme_name = theme_name.strip()

        icon_theme = gtk.pop("icon_theme_name", None)
        if isinstance(icon_theme, str) and icon_theme.strip():
            mod.iconTheme_name = icon_theme.strip()

        cursor_theme = gtk.pop("cursor_theme_name", None)
        if isinstance(cursor_theme, str) and cursor_theme.strip():
            mod.cursorTheme_name = cursor_theme.strip()

        font_spec = gtk.pop("font_name", None)
        if isinstance(font_spec, str) and font_spec.strip():
            font_name, font_size = parse_gtk_font(font_spec)
            font = RegreetFont()
            if font_name:
                font.name = font_name
            if font_size is not None:
                font.size = font_size
            if font.name is not None or font.size is not None:
                mod.font = font

        if not gtk:
            del settings["GTK"]

    if settings:
        mod.settings = settings

    if context.is_file(REGREET_CSS_PATH):
        css = context.read_file(REGREET_CSS_PATH)
        if css is not None and css.strip():
            mod.extraCss = css

    return mod
