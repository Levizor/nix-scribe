"""Scan rtkit-daemon service flags into NixOS ``security.rtkit``.

Reads ``rtkit-daemon.service`` through ``Systemctl.read_unit`` so local
``/etc/systemd/system`` overrides and ``.d/*.conf`` drop-ins take precedence
over vendor units in ``/usr/lib`` or ``/lib``.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.security.rtkit import Rtkit

rtkit = Scanner("security.rtkit")


def _parse_exec_start_args(exec_start: str) -> list[str]:
    parts = exec_start.split()
    return parts[1:] if len(parts) > 1 else []


@rtkit.scanner()
def scan(context: SystemContext) -> Rtkit | None:
    if not context.systemctl.exists("rtkit-daemon"):
        return None

    mod = Rtkit(enable=True)
    unit = context.systemctl.read_unit("rtkit-daemon")
    exec_start = unit.get("Service", "ExecStart") if unit is not None else None
    if exec_start:
        args = _parse_exec_start_args(exec_start)
        if args:
            mod.args = args

    return mod
