"""Scan greetd login manager state from `greetd.service` and `/etc/greetd/config.toml`.

Reads `/etc/greetd/config.toml` across Ubuntu, Fedora, and Arch plus systemd drop-ins
under `greetd.service.d/`. Strips `[terminal].vt` (pinned to 1 in NixOS) and distro
default greeter users (`_greetd`, `greetd`, `greeter`), rewrites known greeter binaries
to Nix store paths, and defers plain `cage ... regreet` commands to `regreet`.
"""

import logging
from typing import Any

from nix_scribe.export.expr import nix_raw
from nix_scribe.export.renderer import escape_nix_string
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.greetd import parse_cage_regreet_args, split_command_head
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.greetd import Greetd

logger = logging.getLogger(__name__)

greetd = Scanner("services.greetd", phase=ScannerPhase.NORMAL)

GREETD_UNIT = "greetd.service"
GREETD_CONFIG_PATHS = ["/etc/greetd/config.toml"]
GREETD_DROPIN_DIRS = [
    "/etc/systemd/system/greetd.service.d",
    "/run/systemd/system/greetd.service.d",
    "/usr/lib/systemd/system/greetd.service.d",
    "/lib/systemd/system/greetd.service.d",
]

# Ubuntu uses _greetd, Fedora uses greetd, and Arch/NixOS use greeter.
DISTRO_GREETER_USERS = frozenset({"greeter", "_greetd", "greetd"})

GREETER_PACKAGE_MAP: dict[str, str] = {
    "agreety": "greetd",
    "tuigreet": "tuigreet",
    "gtkgreet": "gtkgreet",
    "wlgreet": "wlgreet",
}

TEXT_GREETERS = frozenset({"agreety", "tuigreet"})

ACTIVE_RESTART_VALUES = frozenset(
    {"on-success", "always", "on-failure", "on-abnormal", "on-abort", "on-watchdog"}
)


def _apply_dropin_overrides(
    context: SystemContext,
    mod: Greetd,
    *,
    has_initial_session: bool,
) -> None:
    dropin_reader = ConfigReader(context, parse_ini, suffix=".conf", normalize=False)
    dropins = dropin_reader.read_shadowed_configs(GREETD_DROPIN_DIRS)
    service = dropins.get("Service")
    if not isinstance(service, dict):
        return

    std_in = str(service.get("StandardInput", "")).strip().lower()
    if std_in == "tty" or parse_bool(service.get("TTYReset")) is True:
        mod.useTextGreeter = True

    if "Restart" in service:
        restart_val = str(service["Restart"]).strip().lower()
        # NixOS defaults services.greetd.restart = !(settings ? initial_session).
        if restart_val == "no" and not has_initial_session:
            mod.restart = False
        elif restart_val in ACTIVE_RESTART_VALUES and has_initial_session:
            mod.restart = True


@greetd.scanner()
def scan(context: SystemContext) -> Greetd | None:
    if not context.systemctl.is_enabled(GREETD_UNIT):
        return None

    reader = ConfigReader(context, parse_toml, normalize=False)
    settings: dict[str, Any] = reader.read_merge_configs_from_paths_list(
        GREETD_CONFIG_PATHS
    )

    mod = Greetd(enable=True)

    # NixOS pins services.greetd.settings.terminal.vt = 1 without mkDefault, so any other VT conflicts.
    terminal = settings.get("terminal")
    if isinstance(terminal, dict) and "vt" in terminal:
        vt = terminal.pop("vt")
        if vt != 1:
            logger.warning(
                "Omitting greetd terminal.vt=%r because NixOS fixes greetd to VT 1",
                vt,
            )
        if not terminal:
            del settings["terminal"]

    default_session = settings.get("default_session")
    if isinstance(default_session, dict):
        # NixOS creates users.users.greeter and sets default_session.user via mkDefault.
        if default_session.get("user") in DISTRO_GREETER_USERS:
            del default_session["user"]

        raw_cmd = default_session.get("command")
        if isinstance(raw_cmd, str):
            cmd = raw_cmd.strip()
            if not cmd:
                del default_session["command"]
            elif parse_cage_regreet_args(cmd) is not None:
                # Plain cage+regreet commands are owned by services.displayManager.regreet's mkDefault.
                del default_session["command"]
            else:
                head = split_command_head(cmd)
                if head is not None:
                    binary, rest = head
                    if binary in TEXT_GREETERS:
                        mod.useTextGreeter = True
                    pkg = GREETER_PACKAGE_MAP.get(binary)
                    if pkg is not None:
                        escaped_rest = escape_nix_string(rest)[1:-1]
                        default_session["command"] = nix_raw(
                            f'"${{pkgs.{pkg}}}/bin/{binary}{escaped_rest}"'
                        )
                        mod.add_argument("pkgs")
                        if pkg != "greetd":
                            mod.claim(pkg)

        if not default_session:
            del settings["default_session"]

    has_initial_session = isinstance(settings.get("initial_session"), dict)
    _apply_dropin_overrides(context, mod, has_initial_session=has_initial_session)

    if settings:
        mod.settings = settings

    return mod
