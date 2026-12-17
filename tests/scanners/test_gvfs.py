from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.gvfs import gvfs
from nix_scribe.tools.eval import NixEvalResult


def test_gvfs_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.gvfs" in scanners


def test_gvfs_empty_and_user_unit(tmp_path: Path) -> None:
    assert gvfs.scan(SystemContext(tmp_path)) is None

    unit_dir = tmp_path / "usr/lib/systemd/user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "gvfs-daemon.service").write_text(
        "[Unit]\nDescription=gvfs-daemon.service\n", encoding="utf-8"
    )

    mod = gvfs.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gvfs"}

    cfg = emit_config(mod, source="services.gvfs", prefix=mod.prefix)
    assert cfg.get(("services", "gvfs", "enable")).value is True


@pytest.mark.parametrize(
    "marker_path",
    [
        "usr/libexec/gvfsd",
        "usr/lib/gvfs/gvfsd",
        "usr/share/dbus-1/services/org.gtk.vfs.Daemon.service",
    ],
)
def test_gvfs_detected_via_distro_markers(tmp_path: Path, marker_path: str) -> None:
    marker = tmp_path / marker_path
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")

    mod = gvfs.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gvfs"}


def test_gvfs_masked_user_unit_returns_none(tmp_path: Path) -> None:
    marker = tmp_path / "usr/libexec/gvfsd"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    user_dir = tmp_path / "etc/systemd/user"
    user_dir.mkdir(parents=True)
    (user_dir / "gvfs-daemon.service").symlink_to("/dev/null")

    assert gvfs.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_gvfs_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "gvfs-daemon.service").write_text(
        "[Unit]\nDescription=gvfs-daemon.service\n", encoding="utf-8"
    )

    mod = gvfs.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
