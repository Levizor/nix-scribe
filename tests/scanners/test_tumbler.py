from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.tumbler import tumbler
from nix_scribe.tools.eval import NixEvalResult


def test_tumbler_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.tumbler" in scanners


def test_tumbler_empty_and_user_unit(tmp_path: Path) -> None:
    assert tumbler.scan(SystemContext(tmp_path)) is None

    unit_dir = tmp_path / "usr/lib/systemd/user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "tumblerd.service").write_text(
        "[Unit]\nDescription=Thumbnailing service\n", encoding="utf-8"
    )

    mod = tumbler.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"tumbler"}

    cfg = emit_config(mod, source="services.tumbler", prefix=mod.prefix)
    assert cfg.get(("services", "tumbler", "enable")).value is True


@pytest.mark.parametrize(
    "marker_path",
    [
        "usr/lib/tumbler-1/tumblerd",
        "usr/lib64/tumbler-1/tumblerd",
        "usr/lib/x86_64-linux-gnu/tumbler-1/tumblerd",
        "usr/lib/aarch64-linux-gnu/tumbler-1/tumblerd",
        "usr/share/dbus-1/services/org.freedesktop.thumbnails.Thumbnailer1.service",
        "usr/share/dbus-1/services/org.xfce.Tumbler.Thumbnailer1.service",
        "etc/xdg/tumbler/tumbler.rc",
    ],
)
def test_tumbler_detected_via_distro_markers(tmp_path: Path, marker_path: str) -> None:
    marker = tmp_path / marker_path
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")

    mod = tumbler.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"tumbler"}


def test_tumbler_masked_user_unit_returns_none(tmp_path: Path) -> None:
    marker = tmp_path / "usr/lib/tumbler-1/tumblerd"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    user_dir = tmp_path / "etc/systemd/user"
    user_dir.mkdir(parents=True)
    (user_dir / "tumblerd.service").symlink_to("/dev/null")

    assert tumbler.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_tumbler_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "tumblerd.service").write_text(
        "[Unit]\nDescription=Thumbnailing service\n", encoding="utf-8"
    )

    mod = tumbler.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
