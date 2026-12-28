"""Scan Ly TUI display manager from systemd units and `/etc/ly/config.ini`.

Detects both legacy `ly.service` (including `display-manager.service` symlinks)
and modern template instances (`ly@tty*.service`, `ly-kmsconvt@tty*.service` on
Arch). Strips `tty` (set unconditionally to `1` in nixpkgs) and NixOS-managed
store/session path keys from `settings` so host FHS paths do not break NixOS.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.displayManager.ly import Ly

ly = Scanner("services.displayManager.ly", phase=ScannerPhase.NORMAL)

LY_UNIT = "ly.service"
LY_TEMPLATE_UNITS = ("ly@.service", "ly-kmsconvt@.service")
LY_CONFIG_PATHS = ["/etc/ly/config.ini"]

# NixOS sets `settings.tty` unconditionally without mkDefault (other values fail eval),
# injects store paths via `defaultConfig`, and manages auto-login via
# `services.displayManager.autoLogin` (which also creates `ly-autologin` PAM).
SKIPPED_KEYS = frozenset(
    {
        "tty",
        "shutdown_cmd",
        "restart_cmd",
        "service_name",
        "path",
        "term_reset_cmd",
        "term_restore_cursor_cmd",
        "waylandsessions",
        "xsessions",
        "xauth_cmd",
        "x_cmd",
        "setup_cmd",
        "brightness_up_cmd",
        "brightness_down_cmd",
        "auto_login_service",
        "auto_login_session",
        "auto_login_user",
    }
)


def _is_ly_enabled(context: SystemContext) -> bool:
    if context.systemctl.is_enabled(LY_UNIT):
        return True
    return any(
        context.systemctl.enabled_instances(template) for template in LY_TEMPLATE_UNITS
    )


@ly.scanner()
def scan(context: SystemContext) -> Ly | None:
    if not _is_ly_enabled(context):
        return None

    mod = Ly(enable=True)

    # Ly's config.ini is sectionless `key = value`, so parse_kv is used over parse_ini.
    reader = ConfigReader(context, parse_kv, normalize=True)
    raw_config = reader.read_merge_configs_from_paths_list(LY_CONFIG_PATHS)

    settings = {
        key: value for key, value in raw_config.items() if key not in SKIPPED_KEYS
    }
    if settings:
        mod.settings = settings

    return mod
