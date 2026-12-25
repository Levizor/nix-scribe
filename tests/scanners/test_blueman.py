from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.blueman import blueman
from nix_scribe.tools.eval import NixEvalResult


def test_blueman_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.blueman" in scanners


def test_blueman_empty_returns_none(tmp_path: Path) -> None:
    assert blueman.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    "unit_dir",
    [
        "usr/lib/systemd/system",
        "lib/systemd/system",
    ],
)
def test_blueman_detected_via_unit(tmp_path: Path, unit_dir: str) -> None:
    system_dir = tmp_path / unit_dir
    system_dir.mkdir(parents=True)
    (system_dir / "blueman-mechanism.service").write_text(
        "[Unit]\nDescription=Bluetooth management mechanism\n", encoding="utf-8"
    )

    mod = blueman.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"blueman"}

    cfg = emit_config(mod, source="services.blueman", prefix=mod.prefix)
    assert cfg.get(("services", "blueman", "enable")).value is True


def test_blueman_detected_via_binary(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    binary = bin_dir / "blueman-manager"
    binary.write_text("", encoding="utf-8")
    binary.chmod(0o755)

    mod = blueman.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"blueman"}


def test_blueman_masked_unit_returns_none(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    binary = bin_dir / "blueman-manager"
    binary.write_text("", encoding="utf-8")
    binary.chmod(0o755)

    etc_systemd = tmp_path / "etc/systemd/system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "blueman-mechanism.service").symlink_to("/dev/null")

    assert blueman.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_blueman_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    system_dir = tmp_path / "usr/lib/systemd/system"
    system_dir.mkdir(parents=True)
    (system_dir / "blueman-mechanism.service").write_text(
        "[Unit]\nDescription=Bluetooth management mechanism\n", encoding="utf-8"
    )

    mod = blueman.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
