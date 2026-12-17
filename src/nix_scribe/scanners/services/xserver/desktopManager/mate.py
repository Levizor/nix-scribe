"""Scan for the MATE desktop environment.

Checks for `mate-session` (X11) and `mate-wayland-session` markers (`MATE.desktop`,
`mate-wayland.desktop`, or `mate-wayland.sh`). Xorg server enablement is handled
independently by `services.xserver`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.desktopManager.mate import Mate

mate = Scanner("services.xserver.desktopManager.mate", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "mate-session"
WAYLAND_SESSION_FILES = (
    "/usr/share/wayland-sessions/MATE.desktop",
    "/usr/local/share/wayland-sessions/MATE.desktop",
    "/usr/share/wayland-sessions/mate-wayland.desktop",
    "/usr/local/share/wayland-sessions/mate-wayland.desktop",
)
WAYLAND_SESSION_BINARY = "mate-wayland.sh"


@mate.scanner()
def scan(context: SystemContext) -> Mate | None:
    has_x11 = bool(context.find_executable_path(SESSION_BINARY))
    has_wayland = any(context.is_file(path) for path in WAYLAND_SESSION_FILES) or bool(
        context.find_executable_path(WAYLAND_SESSION_BINARY)
    )

    if not has_x11 and not has_wayland:
        return None

    # NixOS mate.nix activates the MATE base environment for either enable or enableWaylandSession.
    return Mate(
        enable=True if has_x11 else None,
        enableWaylandSession=True if has_wayland else None,
    )
