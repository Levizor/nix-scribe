from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import AnnotatedExpr, RawExpr, nix_annotated, nix_raw
from nix_scribe.export.ir import SystemConfiguration
from nix_scribe.export.renderer import NixRenderer
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import ScannerPhase
from nix_scribe.lib.state import ScanState
from nix_scribe.modules.nixos.programs.niri import Niri
from nix_scribe.modules.nixos.services.desktopManager.gnome import Gnome
from nix_scribe.modules.nixos.services.desktopManager.plasma6 import Plasma6
from nix_scribe.modules.nixos.services.displayManager.display_manager import (
    DisplayManager,
)
from nix_scribe.modules.nixos.services.displayManager.plasma_login_manager import (
    PlasmaLoginManager,
)
from nix_scribe.modules.nixos.services.displayManager.sddm import Sddm
from nix_scribe.modules.nixos.services.xserver.displayManager.lightdm import Lightdm
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.programs.niri import niri
from nix_scribe.scanners.services.desktopManager.plasma6 import plasma6
from nix_scribe.scanners.services.displayManager.display_manager import (
    NULL_SESSION_COMMENT,
    display_manager,
)
from nix_scribe.scanners.services.displayManager.sddm import sddm
from nix_scribe.tools.eval import NixEvalResult


def _write_file(root: Path, guest_path: str, content: str) -> None:
    target = root / guest_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _install_enabled_unit(root: Path, unit: str) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text(f"[Unit]\nDescription={unit}\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "graphical.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _state_with(*modules: object) -> ScanState:
    return ScanState(results=modules)  # type: ignore[arg-type]


def test_display_manager_runs_in_late_phase() -> None:
    assert display_manager.phase == ScannerPhase.LATE


def test_display_manager_returns_none_without_state_or_conflict(tmp_path: Path) -> None:
    ctx = SystemContext(tmp_path)
    assert display_manager.scan(ctx, None) is None
    assert display_manager.scan(ctx, ScanState()) is None
    assert display_manager.scan(ctx, _state_with(Plasma6(enable=True))) is None
    assert display_manager.scan(ctx, _state_with(Niri(enable=True))) is None
    # GNOME does not set services.displayManager.defaultSession in NixOS.
    assert (
        display_manager.scan(ctx, _state_with(Plasma6(enable=True), Gnome(enable=True)))
        is None
    )


def test_display_manager_emits_null_on_conflict_without_dm_session(
    tmp_path: Path,
) -> None:
    state = _state_with(Plasma6(enable=True), Niri(enable=True))
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == AnnotatedExpr(
        value=RawExpr("null"),
        comment=NULL_SESSION_COMMENT,
    )

    rendered = NixRenderer().render_configuration(mod.to_config())
    assert "defaultSession = null;" in rendered


def test_display_manager_reads_sddm_autologin_session(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/sddm.conf.d/autologin.conf",
        "[Autologin]\nSession=niri.desktop\n",
    )
    state = _state_with(Plasma6(enable=True), Niri(enable=True), Sddm(enable=True))
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == "niri"


def test_display_manager_reads_sddm_last_session_full_path(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/var/lib/sddm/state.conf",
        "[Last]\nSession=/usr/share/wayland-sessions/plasma.desktop\n",
    )
    state = _state_with(Plasma6(enable=True), Niri(enable=True), Sddm(enable=True))
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == "plasma"


def test_display_manager_reads_plasma_login_manager_autologin(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/plasmalogin.conf",
        "[Autologin]\nSession=plasma\n",
    )
    state = _state_with(
        Plasma6(enable=True), Niri(enable=True), PlasmaLoginManager(enable=True)
    )
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == "plasma"


def test_display_manager_reads_lightdm_seat_session(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/lightdm/lightdm.conf",
        "[Seat:*]\nuser-session=plasma\nautologin-session=niri.desktop\n",
    )
    state = _state_with(Plasma6(enable=True), Niri(enable=True), Lightdm(enable=True))
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == "niri"


def test_display_manager_ignores_unrecognized_dm_session(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/sddm.conf",
        "[Autologin]\nSession=hyprland.desktop\n",
    )
    state = _state_with(Plasma6(enable=True), Niri(enable=True), Sddm(enable=True))
    mod = display_manager.scan(SystemContext(tmp_path), state)

    assert mod is not None
    assert mod.defaultSession == AnnotatedExpr(
        value=RawExpr("null"),
        comment=NULL_SESSION_COMMENT,
    )


def test_display_manager_integrates_with_plasma6_and_niri(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "plasmashell").touch()
    (bin_dir / "niri").touch()

    scribe = NixScribe(
        scanners={
            "services.desktopManager.plasma6": plasma6,
            "programs.niri": niri,
            "services.displayManager": display_manager,
        },
        root_path=tmp_path,
    )
    cfg = scribe.scan()

    entry = cfg.get(("services", "displayManager", "defaultSession"))
    assert entry is not None
    assert entry.value == RawExpr("null")
    assert entry.comment == NULL_SESSION_COMMENT


def test_display_manager_integrates_with_sddm_explicit_session(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "plasmashell").touch()
    (bin_dir / "niri").touch()
    _install_enabled_unit(tmp_path, "sddm.service")
    _write_file(tmp_path, "/etc/sddm.conf", "[Autologin]\nSession=niri\n")

    scribe = NixScribe(
        scanners={
            "services.desktopManager.plasma6": plasma6,
            "programs.niri": niri,
            "services.displayManager.sddm": sddm,
            "services.displayManager": display_manager,
        },
        root_path=tmp_path,
    )
    cfg = scribe.scan()

    entry = cfg.get(("services", "displayManager", "defaultSession"))
    assert entry is not None
    assert entry.value == "niri"


@pytest.mark.nix_eval
def test_multi_de_default_session_null_evaluates_in_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    cfg = SystemConfiguration()
    cfg.merge(Plasma6(enable=True).to_config())
    cfg.merge(Niri(enable=True).to_config())
    cfg.merge(
        DisplayManager(
            defaultSession=nix_annotated(nix_raw("null"), NULL_SESSION_COMMENT)
        ).to_config()
    )
    assert_nix_evaluates(cfg)


@pytest.mark.nix_eval
def test_multi_de_explicit_default_session_evaluates_in_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    cfg = SystemConfiguration()
    cfg.merge(Plasma6(enable=True).to_config())
    cfg.merge(Niri(enable=True).to_config())
    cfg.merge(DisplayManager(defaultSession="niri").to_config())
    assert_nix_evaluates(cfg)
