from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.sunshine import sunshine
from nix_scribe.tools.eval import NixEvalResult


def _create_user_unit(tmp_path: Path, name: str, *, enabled: bool = False) -> Path:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / name
    unit_file.write_text("[Unit]\nDescription=Sunshine\n", encoding="utf-8")

    if enabled:
        wants_dir = (
            tmp_path / "etc" / "systemd" / "user" / "graphical-session.target.wants"
        )
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / name).symlink_to(f"/usr/lib/systemd/user/{name}")

    return unit_file


def test_sunshine_scanner_empty(tmp_path: Path) -> None:
    assert sunshine.scan(SystemContext(tmp_path)) is None


def test_sunshine_scanner_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.sunshine" in scanners


def test_sunshine_scanner_enabled_upstream_user_unit(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "app-dev.lizardbyte.app.Sunshine.service", enabled=True)

    mod = sunshine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.autoStart is True
    assert mod.resolve_claims() == {"sunshine"}

    cfg = emit_config(mod, source="services.sunshine", prefix=mod.prefix)
    assert cfg.get(("services", "sunshine", "enable")).value is True
    assert cfg.get(("services", "sunshine", "autoStart")).value is True


def test_sunshine_scanner_enabled_legacy_user_unit(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "sunshine.service", enabled=True)

    mod = sunshine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.autoStart is True


def test_sunshine_scanner_installed_binary_only(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "sunshine").write_text("", encoding="utf-8")

    mod = sunshine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.autoStart is False
    assert mod.resolve_claims() == {"sunshine"}


def test_sunshine_scanner_unit_present_but_disabled(tmp_path: Path) -> None:
    _create_user_unit(
        tmp_path, "app-dev.lizardbyte.app.Sunshine.service", enabled=False
    )

    mod = sunshine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.autoStart is False


def test_sunshine_scanner_masked_user_unit_returns_none(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "sunshine").write_text("", encoding="utf-8")

    etc_user = tmp_path / "etc" / "systemd" / "user"
    etc_user.mkdir(parents=True)
    (etc_user / "app-dev.lizardbyte.app.Sunshine.service").symlink_to("/dev/null")

    assert sunshine.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_sunshine_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _create_user_unit(tmp_path, "app-dev.lizardbyte.app.Sunshine.service", enabled=True)

    mod = sunshine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_sunshine_autostart_false_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "sunshine").write_text("", encoding="utf-8")

    mod = sunshine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
