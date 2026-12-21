"""Resolve conflicting `services.displayManager.defaultSession` definitions.

Multiple NixOS desktop/WM modules (currently `services.desktopManager.plasma6`
and `programs.niri`) set `services.displayManager.defaultSession = lib.mkDefault ...`,
which fails NixOS evaluation with conflicting definitions when enabled together.
Runs in `LATE` phase, checks active DM configs (SDDM, Plasma Login Manager, LightDM)
for an explicit matching session, and otherwise emits `defaultSession = null` at
normal priority to let the greeter choose without guessing.
"""

from typing import Any

from nix_scribe.export.expr import nix_annotated, nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.lib.state import ScanState
from nix_scribe.modules.nixos.programs.niri import Niri
from nix_scribe.modules.nixos.services.desktopManager.plasma6 import Plasma6
from nix_scribe.modules.nixos.services.displayManager.display_manager import (
    DisplayManager,
)
from nix_scribe.modules.nixos.services.displayManager.plasma_login_manager import (
    PlasmaLoginManager,
)
from nix_scribe.modules.nixos.services.displayManager.sddm import Sddm
from nix_scribe.modules.nixos.services.xserver.displayManager.lightdm import Lightdm

display_manager = Scanner("services.displayManager", phase=ScannerPhase.LATE)

# NixOS modules that set `services.displayManager.defaultSession = lib.mkDefault ...`.
DEFAULT_SESSION_PROVIDERS: tuple[tuple[type[NixModule], str], ...] = (
    (Plasma6, "plasma"),
    (Niri, "niri"),
)

SDDM_CONFIG_PATHS = ["/etc/sddm.conf", "/etc/sddm.conf.d/"]
SDDM_STATE_PATH = "/var/lib/sddm/state.conf"
PLASMALOGIN_CONFIG_PATHS = ["/etc/plasmalogin.conf", "/etc/plasmalogin.conf.d/"]
LIGHTDM_CONFIG_PATHS = [
    "/usr/share/lightdm/lightdm.conf.d",
    "/etc/lightdm/lightdm.conf.d",
    "/etc/lightdm/lightdm.conf",
]

NULL_SESSION_COMMENT = (
    "Multiple desktop environments/window managers set defaultSession; "
    "set explicitly or leave null for greeter selection"
)


def _is_enabled(state: ScanState, cls: type[NixModule]) -> bool:
    mod = state.get(cls)
    return mod is not None and getattr(mod, "enable", False) is True


def _normalize_session_name(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().rsplit("/", 1)[-1]
    if cleaned.endswith(".desktop"):
        cleaned = cleaned[: -len(".desktop")]
    return cleaned or None


def _detect_explicit_session(
    context: SystemContext, state: ScanState, valid_sessions: set[str]
) -> str | None:
    reader = ConfigReader(context, parse_ini, normalize=False, suffix=".conf")
    candidates: list[Any] = []

    if _is_enabled(state, Sddm):
        sddm_cfg = reader.read_merge_configs_from_paths_list(SDDM_CONFIG_PATHS)
        candidates.append(sddm_cfg.get("Autologin", {}).get("Session"))
        sddm_state = reader.read_config(SDDM_STATE_PATH)
        candidates.append(sddm_state.get("Last", {}).get("Session"))

    if _is_enabled(state, PlasmaLoginManager):
        plm_cfg = reader.read_merge_configs_from_paths_list(PLASMALOGIN_CONFIG_PATHS)
        candidates.append(plm_cfg.get("Autologin", {}).get("Session"))

    if _is_enabled(state, Lightdm):
        lightdm_cfg = reader.read_merge_configs_from_paths_list(LIGHTDM_CONFIG_PATHS)
        seat = {**lightdm_cfg.get("SeatDefaults", {}), **lightdm_cfg.get("Seat:*", {})}
        candidates.append(seat.get("autologin-session"))
        candidates.append(seat.get("user-session"))

    # Only accept sessions guaranteed to exist in NixOS sessionData.sessionNames.
    for raw in candidates:
        name = _normalize_session_name(raw)
        if name and name in valid_sessions:
            return name

    return None


@display_manager.scanner()
def scan(
    context: SystemContext, state: ScanState | None = None
) -> DisplayManager | None:
    if state is None:
        return None

    active_sessions = {
        session for cls, session in DEFAULT_SESSION_PROVIDERS if _is_enabled(state, cls)
    }
    if len(active_sessions) < 2:
        return None

    explicit = _detect_explicit_session(context, state, active_sessions)
    if explicit is not None:
        return DisplayManager(defaultSession=explicit)

    return DisplayManager(
        defaultSession=nix_annotated(nix_raw("null"), NULL_SESSION_COMMENT)
    )
