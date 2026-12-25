"""Scan OpenRGB SDK server configuration from `openrgb.service`.

Checks `openrgb.service` enablement across Fedora and Arch (Ubuntu noble has no
`openrgb` package) rather than binary presence alone, because enabling
`services.hardware.openrgb` runs the persistent `openrgb --server` daemon.
Extracts `--server-host`, `--server-port`, and `--profile` / `-p` from the
resolved `ExecStart` command line (including drop-in overrides). Leaves
`motherboard` unset so NixOS derives it from `hardware.cpu.*.updateMicrocode`.
"""

import logging
import shlex

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.hardware.openrgb import Openrgb

logger = logging.getLogger(__name__)

openrgb = Scanner("services.hardware.openrgb", phase=ScannerPhase.NORMAL)

OPENRGB_UNIT = "openrgb.service"


def _apply_exec_start_args(mod: Openrgb, exec_start: str) -> None:
    try:
        parts = shlex.split(exec_start)
    except ValueError as e:
        logger.warning(
            "Failed to parse openrgb.service ExecStart %r: %s", exec_start, e
        )
        return

    i = 1
    while i < len(parts):
        arg = parts[i]
        next_val = parts[i + 1] if i + 1 < len(parts) else None

        if arg == "--server-host" and next_val is not None:
            mod.server_host = next_val
            i += 2
            continue
        if arg.startswith("--server-host="):
            value = arg.split("=", 1)[1]
            if value:
                mod.server_host = value
            i += 1
            continue

        if arg == "--server-port" and next_val is not None:
            port = parse_int(next_val, minimum=0, maximum=65535)
            if port is not None:
                mod.server_port = port
            i += 2
            continue
        if arg.startswith("--server-port="):
            port = parse_int(arg.split("=", 1)[1], minimum=0, maximum=65535)
            if port is not None:
                mod.server_port = port
            i += 1
            continue

        if arg in ("--profile", "-p") and next_val is not None:
            mod.startupProfile = next_val
            i += 2
            continue
        if arg.startswith("--profile="):
            value = arg.split("=", 1)[1]
            if value:
                mod.startupProfile = value
            i += 1
            continue

        i += 1


@openrgb.scanner()
def scan(context: SystemContext) -> Openrgb | None:
    if not context.systemctl.is_enabled(OPENRGB_UNIT):
        return None

    mod = Openrgb(enable=True)

    unit = context.systemctl.read_unit(OPENRGB_UNIT)
    if unit is not None:
        exec_start = unit.get("Service", "ExecStart")
        if exec_start:
            _apply_exec_start_args(mod, exec_start)

    return mod
