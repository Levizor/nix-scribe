from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.input_remapper import input_remapper
from nix_scribe.tools.eval import NixEvalResult


def _enable_unit(
    tmp_path: Path,
    unit_name: str,
    target: str = "multi-user.target",
    unit_dir: str = "usr/lib/systemd/system",
) -> None:
    unit_path = tmp_path / unit_dir / unit_name
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    unit_path.write_text("[Unit]\nDescription=input-remapper\n", encoding="utf-8")

    wants_dir = tmp_path / "etc" / "systemd" / "system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/{unit_dir}/{unit_name}")


def test_input_remapper_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.input-remapper" in scanners


def test_input_remapper_empty(tmp_path: Path) -> None:
    assert input_remapper.scan(SystemContext(tmp_path)) is None


def test_input_remapper_disabled_unit_returns_none(tmp_path: Path) -> None:
    unit_path = (
        tmp_path / "usr" / "lib" / "systemd" / "system" / "input-remapper.service"
    )
    unit_path.parent.mkdir(parents=True)
    unit_path.write_text("[Unit]\nDescription=input-remapper\n", encoding="utf-8")

    assert input_remapper.scan(SystemContext(tmp_path)) is None


def test_input_remapper_masked_unit_returns_none(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "input-remapper.service")
    masked = tmp_path / "etc" / "systemd" / "system" / "input-remapper.service"
    masked.symlink_to("/dev/null")

    assert input_remapper.scan(SystemContext(tmp_path)) is None


def test_input_remapper_enabled_fedora_layout(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "input-remapper.service", target="multi-user.target")

    mod = input_remapper.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.serviceWantedBy == ["multi-user.target"]
    assert mod.resolve_claims() == {"input-remapper"}

    cfg = emit_config(mod, source="services.input-remapper", prefix=mod.prefix)
    assert cfg.get(("services", "input-remapper", "enable")).value is True
    assert cfg.get(("services", "input-remapper", "serviceWantedBy")).value == [
        "multi-user.target"
    ]


def test_input_remapper_enabled_ubuntu_daemon_unit(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "input-remapper-daemon.service",
        target="graphical.target",
        unit_dir="lib/systemd/system",
    )

    mod = input_remapper.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.serviceWantedBy == ["graphical.target"]
    assert mod.resolve_claims() == {"input-remapper"}


def test_input_remapper_config_dir_without_unit(tmp_path: Path) -> None:
    (tmp_path / "etc" / "input-remapper").mkdir(parents=True)

    mod = input_remapper.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.serviceWantedBy == []


@pytest.mark.nix_eval
def test_input_remapper_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "input-remapper.service", target="multi-user.target")

    mod = input_remapper.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
