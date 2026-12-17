from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.steam import steam
from nix_scribe.tools.eval import NixEvalResult


def test_steam_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.steam" in scanners


def test_steam_empty_root(tmp_path: Path) -> None:
    assert steam.scan(SystemContext(tmp_path)) is None


def test_steam_binary_and_protontricks(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "steam").touch()

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.protontricks_enable is None
    assert mod.resolve_claims() == {"steam"}

    (bin_dir / "protontricks").touch()
    mod_with_pt = steam.scan(SystemContext(tmp_path))
    assert mod_with_pt is not None
    assert mod_with_pt.enable is True
    assert mod_with_pt.protontricks_enable is True
    assert mod_with_pt.resolve_claims() == {"steam", "protontricks"}

    cfg = emit_config(mod_with_pt, source="programs.steam", prefix=mod_with_pt.prefix)
    assert cfg.get(("programs", "steam", "enable")).value is True
    assert cfg.get(("programs", "steam", "protontricks", "enable")).value is True


def test_steam_ubuntu_games_path(tmp_path: Path) -> None:
    games_dir = tmp_path / "usr/games"
    games_dir.mkdir(parents=True)
    (games_dir / "steam").touch()

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"steam"}


def test_steam_desktop_entry_fallback(tmp_path: Path) -> None:
    apps_dir = tmp_path / "usr/share/applications"
    apps_dir.mkdir(parents=True)
    (apps_dir / "steam.desktop").write_text("[Desktop Entry]\nName=Steam\n")

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_protontricks_alone_does_not_enable_steam(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "protontricks").touch()
    (bin_dir / "mangohud").touch()

    compat_dir = tmp_path / "usr/share/steam/compatibilitytools.d"
    compat_dir.mkdir(parents=True)
    (compat_dir / "proton-ge-custom").mkdir()

    assert steam.scan(SystemContext(tmp_path)) is None


def test_steam_extra_compat_packages(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "steam").touch()
    (bin_dir / "steamtinkerlaunch").touch()

    compat_dir = tmp_path / "usr/share/steam/compatibilitytools.d"
    compat_dir.mkdir(parents=True)
    for name in ("proton-ge-custom", "proton-cachyos", "luxtorpeda", "Steam-Play-None"):
        (compat_dir / name).mkdir()

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None
    expected = [
        "luxtorpeda-bin",
        "proton-cachyos-bin",
        "proton-ge-bin",
        "steam-play-none",
        "steamtinkerlaunch",
    ]
    assert mod.extraCompatPackages == nix_with_expr(
        "pkgs", [nix_raw(attr) for attr in expected]
    )
    assert mod.resolve_claims() == {"steam", *expected}


def test_steam_extra_packages_left_unclaimed(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "steam").touch()
    (bin_dir / "gamescope").touch()
    (bin_dir / "mangohud").touch()

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraPackages == nix_with_expr(
        "pkgs", [nix_raw("gamescope"), nix_raw("mangohud")]
    )
    assert mod.resolve_claims() == {"steam"}


@pytest.mark.nix_eval
def test_steam_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "steam").touch()
    (bin_dir / "protontricks").touch()
    (bin_dir / "gamescope").touch()
    (bin_dir / "mangohud").touch()

    compat_dir = tmp_path / "usr/share/steam/compatibilitytools.d"
    compat_dir.mkdir(parents=True)
    for name in ("proton-ge-custom", "proton-cachyos", "luxtorpeda"):
        (compat_dir / name).mkdir()

    mod = steam.scan(SystemContext(tmp_path))
    assert mod is not None

    cfg = emit_config(mod, source="programs.steam", prefix=mod.prefix)
    # pkgs.steam is unfree; enable allowUnfree so toplevel evaluation succeeds.
    cfg.set_option(("nixpkgs", "config", "allowUnfree"), True, source="test")

    assert assert_nix_evaluates(cfg).ok
