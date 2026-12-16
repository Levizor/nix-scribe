from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.labwc import Labwc
from nix_scribe.modules.nixos.programs.niri import Niri
from nix_scribe.modules.nixos.programs.river_classic import RiverClassic
from nix_scribe.modules.nixos.programs.sway import Sway
from nix_scribe.modules.nixos.programs.wayfire import Wayfire
from nix_scribe.scanners.programs.labwc import labwc
from nix_scribe.scanners.programs.niri import niri
from nix_scribe.scanners.programs.river_classic import river_classic
from nix_scribe.scanners.programs.sway import sway
from nix_scribe.scanners.programs.wayfire import wayfire
from nix_scribe.tools.eval import NixEvalResult

WAYLAND_WM_CASES: list[tuple[Scanner, type[NixModule], str, str, str, set[str]]] = [
    (sway, Sway, "sway", "sway.desktop", "sway", {"sway"}),
    (niri, Niri, "niri", "niri.desktop", "niri", {"niri"}),
    (
        river_classic,
        RiverClassic,
        "river",
        "river.desktop",
        "river-classic",
        {"river-classic", "river"},
    ),
    (labwc, Labwc, "labwc", "labwc.desktop", "labwc", {"labwc"}),
    (wayfire, Wayfire, "wayfire", "wayfire.desktop", "wayfire", {"wayfire"}),
]


@pytest.mark.parametrize(
    ("scanner", "contract", "binary", "desktop_file", "attr_name", "expected_claims"),
    WAYLAND_WM_CASES,
    ids=[case[4] for case in WAYLAND_WM_CASES],
)
def test_wayland_wm_empty(
    tmp_path: Path,
    scanner: Scanner,
    contract: type[NixModule],
    binary: str,
    desktop_file: str,
    attr_name: str,
    expected_claims: set[str],
) -> None:
    assert scanner.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    ("scanner", "contract", "binary", "desktop_file", "attr_name", "expected_claims"),
    WAYLAND_WM_CASES,
    ids=[case[4] for case in WAYLAND_WM_CASES],
)
def test_wayland_wm_detected_by_binary(
    tmp_path: Path,
    scanner: Scanner,
    contract: type[NixModule],
    binary: str,
    desktop_file: str,
    attr_name: str,
    expected_claims: set[str],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod: Any = scanner.scan(SystemContext(tmp_path))
    assert isinstance(mod, contract)
    assert mod.enable is True
    assert mod.resolve_claims() == expected_claims

    cfg = emit_config(mod, source=scanner.name, prefix=mod.prefix)
    entry = cfg.get(("programs", attr_name, "enable"))
    assert entry is not None
    assert entry.value is True


@pytest.mark.parametrize(
    ("scanner", "contract", "binary", "desktop_file", "attr_name", "expected_claims"),
    WAYLAND_WM_CASES,
    ids=[case[4] for case in WAYLAND_WM_CASES],
)
def test_wayland_wm_detected_by_session_desktop_file(
    tmp_path: Path,
    scanner: Scanner,
    contract: type[NixModule],
    binary: str,
    desktop_file: str,
    attr_name: str,
    expected_claims: set[str],
) -> None:
    sessions_dir = tmp_path / "usr" / "share" / "wayland-sessions"
    sessions_dir.mkdir(parents=True)
    (sessions_dir / desktop_file).write_text(
        f"[Desktop Entry]\nName={attr_name}\nExec={binary}\nType=Application\n",
        encoding="utf-8",
    )

    mod: Any = scanner.scan(SystemContext(tmp_path))
    assert isinstance(mod, contract)
    assert mod.enable is True
    assert mod.resolve_claims() == expected_claims


def test_sway_and_labwc_ignore_leftover_etc_configs_without_binary_or_session(
    tmp_path: Path,
) -> None:
    (tmp_path / "etc" / "sway").mkdir(parents=True)
    (tmp_path / "etc" / "sway" / "config").write_text(
        "set $mod Mod4\n", encoding="utf-8"
    )
    (tmp_path / "etc" / "xdg" / "labwc").mkdir(parents=True)
    (tmp_path / "etc" / "xdg" / "labwc" / "rc.xml").write_text(
        "<labwc_config/>\n", encoding="utf-8"
    )

    context = SystemContext(tmp_path)
    assert sway.scan(context) is None
    assert labwc.scan(context) is None


@pytest.mark.nix_eval
@pytest.mark.parametrize(
    ("scanner", "contract", "binary", "desktop_file", "attr_name", "expected_claims"),
    WAYLAND_WM_CASES,
    ids=[case[4] for case in WAYLAND_WM_CASES],
)
def test_wayland_wm_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
    scanner: Scanner,
    contract: type[NixModule],
    binary: str,
    desktop_file: str,
    attr_name: str,
    expected_claims: set[str],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = scanner.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr
