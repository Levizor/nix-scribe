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
from nix_scribe.lib.parsers.ini import parse_bool
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.greetd import Greetd

logger = logging.getLogger(__name__)

greetd = Scanner("services.greetd", phase=ScannerPhase.NORMAL)

GREETD_UNIT = "greetd.service"
GREETD_CONFIG_PATHS = ["/etc/greetd/config.toml"]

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
    # Exclude vendor greetd.service because it ships Restart=always regardless of initial_session.
    dropins = context.systemctl.read_unit(GREETD_UNIT, include_base=False)
    if dropins is None:
        return

    std_in = (dropins.get("Service", "StandardInput") or "").strip().lower()
    if std_in == "tty" or parse_bool(dropins.get("Service", "TTYReset")) is True:
        mod.useTextGreeter = True

    restart = dropins.get("Service", "Restart")
    if restart is not None:
        restart_val = restart.strip().lower()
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
                        escaped_binary = escape_nix_string(binary)[1:-1]
                        escaped_rest = escape_nix_string(rest)[1:-1]
                        default_session["command"] = nix_raw(
                            f'"${{pkgs.{pkg}}}/bin/{escaped_binary}{escaped_rest}"'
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
