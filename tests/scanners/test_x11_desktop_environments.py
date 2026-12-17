from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.cinnamon import CINNAMON_APPS_PACKAGES
from nix_scribe.modules.nixos.services.desktopManager.cinnamon import CINNAMON_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.lxqt import LXQT_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.mate import MATE_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.xfce import (
    XFCE_CORE_PACKAGES,
    XFCE_DESKTOP_PACKAGES,
    XFCE_SCREENSAVER_PACKAGES,
    XFCE_XFWM_PACKAGES,
)
from nix_scribe.scanners.services.cinnamon import cinnamon_apps
from nix_scribe.scanners.services.desktopManager.cinnamon import cinnamon
from nix_scribe.scanners.services.xserver.desktopManager.lxqt import lxqt
from nix_scribe.scanners.services.xserver.desktopManager.mate import mate
from nix_scribe.scanners.services.xserver.desktopManager.xfce import xfce
from nix_scribe.scanners.xdg.portal import portal
from nix_scribe.tools.eval import NixEvalResult


def test_xfce_scanner_full_and_minimal(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert xfce.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xfce4-session").touch()

    minimal = xfce.scan(context)
    assert minimal is not None
    assert minimal.enable is True
    assert minimal.noDesktop is True
    assert minimal.enableXfwm is False
    assert minimal.enableScreensaver is False
    assert minimal.enableWaylandSession is None
    assert minimal.resolve_claims() == XFCE_CORE_PACKAGES

    for binary in ("xfce4-panel", "xfwm4", "xfce4-screensaver"):
        (bin_dir / binary).touch()

    full = xfce.scan(context)
    assert full is not None
    assert full.enable is True
    assert full.noDesktop is None
    assert full.enableXfwm is None
    assert full.enableScreensaver is None
    assert full.resolve_claims() == (
        XFCE_CORE_PACKAGES
        | XFCE_DESKTOP_PACKAGES
        | XFCE_XFWM_PACKAGES
        | XFCE_SCREENSAVER_PACKAGES
    )

    cfg = emit_config(full, source=xfce.name, prefix=full.prefix)
    assert isinstance(cfg, SystemConfiguration)
    assert (
        cfg.get(("services", "xserver", "desktopManager", "xfce", "enable")).value
        is True
    )


@pytest.mark.parametrize(
    ("exec_line", "expected_compositor"),
    [
        ("startxfce4 --wayland", None),
        ("startxfce4 --wayland wayfire", "wayfire"),
    ],
)
def test_xfce_wayland_session(
    tmp_path: Path, exec_line: str, expected_compositor: str | None
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xfce4-session").touch()

    session_file = tmp_path / "usr/share/wayland-sessions/xfce-wayland.desktop"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(f"[Desktop Entry]\nExec={exec_line}\n", encoding="utf-8")

    mod = xfce.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enableWaylandSession is True
    assert mod.waylandSessionCompositor == expected_compositor
    assert "xdg-desktop-portal-wlr" in mod.resolve_claims()


def test_cinnamon_scanner(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert cinnamon.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "cinnamon-session").touch()

    mod = cinnamon.scan(context)
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == CINNAMON_PACKAGES
    assert {"cinnamon", "cinnamon-session", "muffin", "nemo"} <= mod.resolve_claims()

    cfg = emit_config(mod, source=cinnamon.name, prefix=mod.prefix)
    assert isinstance(cfg, SystemConfiguration)
    assert cfg.get(("services", "desktopManager", "cinnamon", "enable")).value is True


def test_cinnamon_apps_scanner(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xed").touch()

    # Do not enable services.cinnamon.apps for standalone Mint apps without Cinnamon.
    assert cinnamon_apps.scan(context) is None

    (bin_dir / "cinnamon-session").touch()
    with_apps = cinnamon_apps.scan(context)
    assert with_apps is not None
    assert with_apps.enable is True
    assert with_apps.resolve_claims() == CINNAMON_APPS_PACKAGES

    (bin_dir / "xed").unlink()
    without_apps = cinnamon_apps.scan(context)
    assert without_apps is not None
    assert without_apps.enable is False
    assert without_apps.resolve_claims() == set()


def test_mate_scanner(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert mate.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "mate-session").touch()

    mod = mate.scan(context)
    assert mod is not None
    assert mod.enable is True
    assert mod.enableWaylandSession is None
    assert mod.resolve_claims() == MATE_PACKAGES
    assert {"mate-session-manager", "marco", "caja", "mate-panel"} <= (
        mod.resolve_claims()
    )

    cfg = emit_config(mod, source=mate.name, prefix=mod.prefix)
    assert isinstance(cfg, SystemConfiguration)
    assert (
        cfg.get(("services", "xserver", "desktopManager", "mate", "enable")).value
        is True
    )


def test_mate_wayland_only(tmp_path: Path) -> None:
    session_file = tmp_path / "usr/share/wayland-sessions/MATE.desktop"
    session_file.parent.mkdir(parents=True)
    session_file.write_text("[Desktop Entry]\nExec=mate-wayland.sh\n", encoding="utf-8")

    mod = mate.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is None
    assert mod.enableWaylandSession is True
    assert "mate-wayland-session" in mod.resolve_claims()


@pytest.mark.parametrize("binary", ["lxqt-session", "startlxqt"])
def test_lxqt_scanner(tmp_path: Path, binary: str) -> None:
    context = SystemContext(tmp_path)
    assert lxqt.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = lxqt.scan(context)
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == LXQT_PACKAGES
    assert {"lxqt.lxqt-session", "lxqt.lxqt-panel", "pcmanfm-qt", "openbox"} <= (
        mod.resolve_claims()
    )

    cfg = emit_config(mod, source=lxqt.name, prefix=mod.prefix)
    assert isinstance(cfg, SystemConfiguration)
    assert (
        cfg.get(("services", "xserver", "desktopManager", "lxqt", "enable")).value
        is True
    )


def test_x11_desktop_environment_scanners_discovered() -> None:
    discovered = ScannerLoader().discover()
    assert {
        "services.xserver.desktopManager.xfce",
        "services.desktopManager.cinnamon",
        "services.cinnamon.apps",
        "services.xserver.desktopManager.mate",
        "services.xserver.desktopManager.lxqt",
    } <= set(discovered)


@pytest.mark.nix_eval
@pytest.mark.parametrize(
    ("scanner", "binary"),
    [
        (xfce, "xfce4-session"),
        (cinnamon, "cinnamon-session"),
        (mate, "mate-session"),
        (lxqt, "lxqt-session"),
    ],
    ids=["xfce", "cinnamon", "mate", "lxqt"],
)
def test_x11_desktop_environments_evaluate_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
    scanner: Scanner,
    binary: str,
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = scanner.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_xfce_wayland_and_minimal_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xfce4-session").touch()
    session_file = tmp_path / "usr/share/wayland-sessions/xfce-wayland.desktop"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "[Desktop Entry]\nExec=startxfce4 --wayland wayfire\n", encoding="utf-8"
    )

    mod = xfce.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_mate_wayland_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    session_file = tmp_path / "usr/share/wayland-sessions/MATE.desktop"
    session_file.parent.mkdir(parents=True)
    session_file.write_text("[Desktop Entry]\nExec=mate-wayland.sh\n", encoding="utf-8")

    mod = mate.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
@pytest.mark.parametrize("with_apps", [True, False])
def test_cinnamon_and_apps_evaluate_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
    with_apps: bool,
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "cinnamon-session").touch()
    if with_apps:
        (bin_dir / "xed").touch()

    context = SystemContext(tmp_path)
    merged = SystemConfiguration()
    for name, scanner in (
        ("services.desktopManager.cinnamon", cinnamon),
        ("services.cinnamon.apps", cinnamon_apps),
    ):
        mod = scanner.scan(context)
        assert mod is not None
        merged.merge(emit_config(mod, source=name, prefix=mod.prefix))

    assert assert_nix_evaluates(merged).ok


@pytest.mark.nix_eval
def test_lxqt_with_portal_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "lxqt-session").touch()

    portals_dir = tmp_path / "usr/share/xdg-desktop-portal/portals"
    portals_dir.mkdir(parents=True)
    (portals_dir / "lxqt.portal").write_text("[portal]\n", encoding="utf-8")

    context = SystemContext(tmp_path)
    merged = SystemConfiguration()
    for name, scanner in (
        ("services.xserver.desktopManager.lxqt", lxqt),
        ("xdg.portal", portal),
    ):
        mod = scanner.scan(context)
        assert mod is not None
        merged.merge(emit_config(mod, source=name, prefix=mod.prefix))

    assert assert_nix_evaluates(merged).ok
