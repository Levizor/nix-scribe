from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.mullvad_vpn import mullvad_vpn
from nix_scribe.tools.eval import NixEvalResult


def _enable_unit(root: Path, unit: str, target: str = "multi-user.target") -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=Test\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _create_binary(root: Path, name: str) -> None:
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / name
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)


def test_mullvad_vpn_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert mullvad_vpn.scan(context) is None


def test_mullvad_vpn_scanner_headless_daemon_only(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "mullvad-daemon.service")

    mod = mullvad_vpn.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableEarlyBootBlocking is False
    assert mod.enableExcludeWrapper is False
    assert mod.gui_enable is False
    assert mod.resolve_claims() == {"mullvad"}

    cfg = emit_config(mod, source="services.mullvad_vpn", prefix=mod.prefix)
    assert cfg.get(("services", "mullvad-vpn", "enable")).value is True
    assert (
        cfg.get(("services", "mullvad-vpn", "enableEarlyBootBlocking")).value is False
    )
    assert cfg.get(("services", "mullvad-vpn", "enableExcludeWrapper")).value is False
    assert cfg.get(("services", "mullvad-vpn", "gui", "enable")).value is False


def test_mullvad_vpn_scanner_arch_full(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "mullvad-daemon.service")
    _enable_unit(
        tmp_path,
        "mullvad-early-boot-blocking.service",
        target="mullvad-daemon.service",
    )
    _create_binary(tmp_path, "mullvad-exclude")
    _create_binary(tmp_path, "mullvad-vpn")

    mod = mullvad_vpn.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableEarlyBootBlocking is True
    assert mod.enableExcludeWrapper is True
    assert mod.gui_enable is True
    assert mod.resolve_claims() == {"mullvad", "mullvad-vpn"}


def test_mullvad_vpn_scanner_opt_gui_and_desktop_entry(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "mullvad-daemon.service")
    _create_binary(tmp_path, "mullvad-exclude")
    gui_dir = tmp_path / "opt" / "Mullvad VPN"
    gui_dir.mkdir(parents=True)
    (gui_dir / "mullvad-gui").write_text("", encoding="utf-8")

    mod = mullvad_vpn.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.gui_enable is True
    assert mod.resolve_claims() == {"mullvad", "mullvad-vpn"}


def test_mullvad_vpn_scanner_desktop_entry_only(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "mullvad-daemon.service")
    apps_dir = tmp_path / "usr" / "share" / "applications"
    apps_dir.mkdir(parents=True)
    (apps_dir / "mullvad-vpn.desktop").write_text(
        "[Desktop Entry]\nName=Mullvad VPN\n", encoding="utf-8"
    )

    mod = mullvad_vpn.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.gui_enable is True
    assert mod.resolve_claims() == {"mullvad", "mullvad-vpn"}


def test_mullvad_vpn_scanner_unit_without_daemon_ignored(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "mullvad-early-boot-blocking.service",
        target="mullvad-daemon.service",
    )
    _create_binary(tmp_path, "mullvad-exclude")
    _create_binary(tmp_path, "mullvad-vpn")

    assert mullvad_vpn.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_mullvad_vpn_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "mullvad-daemon.service")
    _enable_unit(
        tmp_path,
        "mullvad-early-boot-blocking.service",
        target="mullvad-daemon.service",
    )
    _create_binary(tmp_path, "mullvad-exclude")
    _create_binary(tmp_path, "mullvad-vpn")

    mod = mullvad_vpn.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
