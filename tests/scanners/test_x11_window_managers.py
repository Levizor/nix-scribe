from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.xserver.windowManager.awesome import Awesome
from nix_scribe.modules.nixos.services.xserver.windowManager.bspwm import Bspwm
from nix_scribe.modules.nixos.services.xserver.windowManager.i3 import I3
from nix_scribe.modules.nixos.services.xserver.windowManager.openbox import Openbox
from nix_scribe.modules.nixos.services.xserver.windowManager.qtile import Qtile
from nix_scribe.modules.nixos.services.xserver.windowManager.xmonad import Xmonad
from nix_scribe.scanners.services.xserver.windowManager.awesome import awesome
from nix_scribe.scanners.services.xserver.windowManager.bspwm import bspwm
from nix_scribe.scanners.services.xserver.windowManager.i3 import i3
from nix_scribe.scanners.services.xserver.windowManager.openbox import openbox
from nix_scribe.scanners.services.xserver.windowManager.qtile import qtile
from nix_scribe.scanners.services.xserver.windowManager.xmonad import xmonad
from nix_scribe.tools.eval import NixEvalResult

WM_CASES: list[tuple[str, Scanner, type[NixModule], str, str, set[str]]] = [
    (
        "i3",
        i3,
        I3,
        "i3",
        "/usr/share/xsessions/i3.desktop",
        {"i3", "dmenu", "i3status", "i3lock"},
    ),
    (
        "awesome",
        awesome,
        Awesome,
        "awesome",
        "/usr/share/xsessions/awesome.desktop",
        {"awesome"},
    ),
    (
        "bspwm",
        bspwm,
        Bspwm,
        "bspwm",
        "/usr/share/xsessions/bspwm.desktop",
        {"bspwm", "sxhkd"},
    ),
    (
        "openbox",
        openbox,
        Openbox,
        "openbox",
        "/usr/share/xsessions/openbox.desktop",
        {"openbox"},
    ),
    (
        "qtile",
        qtile,
        Qtile,
        "qtile",
        "/usr/share/xsessions/qtile.desktop",
        {"python313Packages.qtile", "python314Packages.qtile"},
    ),
    (
        "xmonad",
        xmonad,
        Xmonad,
        "xmonad",
        "/usr/share/xsessions/xmonad.desktop",
        {"haskellPackages.xmonad", "xmonad-with-packages"},
    ),
]


@pytest.mark.parametrize(
    ("name", "scanner", "contract_cls", "binary", "xsession", "claims"),
    WM_CASES,
    ids=[case[0] for case in WM_CASES],
)
def test_x11_wm_scanner_empty(
    tmp_path: Path,
    name: str,
    scanner: Scanner,
    contract_cls: type[NixModule],
    binary: str,
    xsession: str,
    claims: set[str],
) -> None:
    assert scanner.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    ("name", "scanner", "contract_cls", "binary", "xsession", "claims"),
    WM_CASES,
    ids=[case[0] for case in WM_CASES],
)
def test_x11_wm_scanner_binary(
    tmp_path: Path,
    name: str,
    scanner: Scanner,
    contract_cls: type[NixModule],
    binary: str,
    xsession: str,
    claims: set[str],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = scanner.scan(SystemContext(tmp_path))
    assert isinstance(mod, contract_cls)
    assert mod.enable is True
    assert mod.resolve_claims() == claims

    cfg = emit_config(mod, source=scanner.name, prefix=mod.prefix)
    assert (
        cfg.get(("services", "xserver", "windowManager", name, "enable")).value is True
    )


@pytest.mark.parametrize(
    ("name", "scanner", "contract_cls", "binary", "xsession", "claims"),
    WM_CASES,
    ids=[case[0] for case in WM_CASES],
)
def test_x11_wm_scanner_xsession_fallback(
    tmp_path: Path,
    name: str,
    scanner: Scanner,
    contract_cls: type[NixModule],
    binary: str,
    xsession: str,
    claims: set[str],
) -> None:
    session_file = tmp_path / xsession.lstrip("/")
    session_file.parent.mkdir(parents=True)
    session_file.write_text(f"[Desktop Entry]\nName={name}\nExec={binary}\n")

    mod = scanner.scan(SystemContext(tmp_path))
    assert isinstance(mod, contract_cls)
    assert mod.enable is True


def test_qtile_scanner_wayland_session_and_local_bin(tmp_path: Path) -> None:
    wayland_root = tmp_path / "wayland"
    session_file = wayland_root / "usr/share/wayland-sessions/qtile-wayland.desktop"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "[Desktop Entry]\nName=Qtile (Wayland)\nExec=qtile start -b wayland\n"
    )

    wayland_mod = qtile.scan(SystemContext(wayland_root))
    assert isinstance(wayland_mod, Qtile)
    assert wayland_mod.enable is True

    pip_root = tmp_path / "pip"
    local_bin = pip_root / "usr/local/bin"
    local_bin.mkdir(parents=True)
    (local_bin / "qtile").touch()

    pip_mod = qtile.scan(SystemContext(pip_root))
    assert isinstance(pip_mod, Qtile)
    assert pip_mod.enable is True


def test_x11_wm_scanners_discovered_by_loader() -> None:
    discovered = set(ScannerLoader().discover())
    expected = {f"services.xserver.windowManager.{case[0]}" for case in WM_CASES}
    assert expected.issubset(discovered)


@pytest.mark.nix_eval
@pytest.mark.parametrize(
    ("name", "scanner", "contract_cls", "binary", "xsession", "claims"),
    WM_CASES,
    ids=[case[0] for case in WM_CASES],
)
def test_x11_wm_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
    name: str,
    scanner: Scanner,
    contract_cls: type[NixModule],
    binary: str,
    xsession: str,
    claims: set[str],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = scanner.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, f"{name} failed nix_eval: {result.stderr}"
