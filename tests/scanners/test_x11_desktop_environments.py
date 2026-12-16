from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.desktopManager.cinnamon import CINNAMON_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.lxqt import LXQT_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.mate import MATE_PACKAGES
from nix_scribe.modules.nixos.services.xserver.desktopManager.xfce import XFCE_PACKAGES
from nix_scribe.scanners.services.desktopManager.cinnamon import cinnamon
from nix_scribe.scanners.services.xserver.desktopManager.lxqt import lxqt
from nix_scribe.scanners.services.xserver.desktopManager.mate import mate
from nix_scribe.scanners.services.xserver.desktopManager.xfce import xfce
from nix_scribe.tools.eval import NixEvalResult


def test_xfce_scanner(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert xfce.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xfce4-session").touch()

    mod = xfce.scan(context)
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == XFCE_PACKAGES
    assert {"xfce4-session", "xfwm4", "xfce4-panel", "thunar"} <= mod.resolve_claims()

    cfg = emit_config(mod, source=xfce.name, prefix=mod.prefix)
    assert isinstance(cfg, SystemConfiguration)
    assert (
        cfg.get(("services", "xserver", "desktopManager", "xfce", "enable")).value
        is True
    )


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


def test_mate_scanner(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert mate.scan(context) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "mate-session").touch()

    mod = mate.scan(context)
    assert mod is not None
    assert mod.enable is True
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
