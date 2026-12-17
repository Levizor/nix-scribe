"""Scan for the Xfce desktop environment.

Checks for `xfce4-session`, optional desktop/wm/screensaver binaries (`xfdesktop`,
`xfce4-panel`, `xfwm4`, `xfce4-screensaver`), and `xfce-wayland.desktop` for
experimental Wayland session and compositor settings.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.xserver.desktopManager.xfce import (
    XFCE_DESKTOP_PACKAGES,
    XFCE_SCREENSAVER_PACKAGES,
    XFCE_XFWM_PACKAGES,
    Xfce,
)

xfce = Scanner("services.xserver.desktopManager.xfce", phase=ScannerPhase.NORMAL)

SESSION_BINARY = "xfce4-session"
DESKTOP_BINARIES = ("xfdesktop", "xfce4-panel")
XFWM_BINARY = "xfwm4"
SCREENSAVER_BINARY = "xfce4-screensaver"
WAYLAND_SESSION_FILES = (
    "/usr/share/wayland-sessions/xfce-wayland.desktop",
    "/usr/local/share/wayland-sessions/xfce-wayland.desktop",
)


def _parse_wayland_compositor(exec_line: str) -> str | None:
    before, sep, after = exec_line.partition("--wayland")
    if not sep or "startxfce4" not in before:
        return None
    compositor = after.strip()
    return compositor or None


@xfce.scanner()
def scan(context: SystemContext) -> Xfce | None:
    if not context.find_executable_path(SESSION_BINARY):
        return None

    mod = Xfce(enable=True)

    # Claim optional component packages only when present so disabled components are not hidden.
    if any(context.find_executable_path(binary) for binary in DESKTOP_BINARIES):
        mod.claim(*XFCE_DESKTOP_PACKAGES)
    else:
        mod.noDesktop = True

    if context.find_executable_path(XFWM_BINARY):
        mod.claim(*XFCE_XFWM_PACKAGES)
    else:
        mod.enableXfwm = False

    if context.find_executable_path(SCREENSAVER_BINARY):
        mod.claim(*XFCE_SCREENSAVER_PACKAGES)
    else:
        mod.enableScreensaver = False

    reader = ConfigReader(context, parse_ini, normalize=False)
    for session_file in WAYLAND_SESSION_FILES:
        if not context.is_file(session_file):
            continue
        mod.enableWaylandSession = True
        parsed = reader.read_config(session_file)
        entry = parsed.get("Desktop Entry")
        if isinstance(entry, dict):
            exec_line = entry.get("Exec")
            if isinstance(exec_line, str):
                compositor = _parse_wayland_compositor(exec_line)
                if compositor:
                    mod.waylandSessionCompositor = compositor
        break

    return mod
