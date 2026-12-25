from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.appimage import appimage
from nix_scribe.tools.eval import NixEvalResult

APPIMAGE_BINFMT_CONF = ":appimage-type2:M:8:AI\\x02::/usr/bin/appimagelauncher:\n"

UNRELATED_BINFMT_CONF = ":qemu-aarch64:M:0:\\x7fELF::/usr/bin/qemu-aarch64-static:F\n"


def test_appimage_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.appimage" in scanners


def test_appimage_empty_root(tmp_path: Path) -> None:
    assert appimage.scan(SystemContext(tmp_path)) is None


def test_appimage_unrelated_binfmt_returns_none(tmp_path: Path) -> None:
    binfmt_dir = tmp_path / "etc/binfmt.d"
    binfmt_dir.mkdir(parents=True)
    (binfmt_dir / "qemu.conf").write_text(UNRELATED_BINFMT_CONF, encoding="utf-8")

    assert appimage.scan(SystemContext(tmp_path)) is None


def test_appimage_binary_only_enables_without_binfmt(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "appimagelauncher").touch()

    mod = appimage.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.binfmt is None
    assert mod.resolve_claims() == {"appimage-run"}

    cfg = emit_config(mod, source="programs.appimage", prefix=mod.prefix)
    assert cfg.get(("programs", "appimage", "enable")).value is True
    assert cfg.get(("programs", "appimage", "binfmt")) is None


def test_appimage_binfmt_in_etc_enables_binfmt(tmp_path: Path) -> None:
    binfmt_dir = tmp_path / "etc/binfmt.d"
    binfmt_dir.mkdir(parents=True)
    (binfmt_dir / "appimage.conf").write_text(APPIMAGE_BINFMT_CONF, encoding="utf-8")

    mod = appimage.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.binfmt is True
    assert mod.resolve_claims() == {"appimage-run"}

    cfg = emit_config(mod, source="programs.appimage", prefix=mod.prefix)
    assert cfg.get(("programs", "appimage", "enable")).value is True
    assert cfg.get(("programs", "appimage", "binfmt")).value is True


def test_appimage_binfmt_masked_in_etc(tmp_path: Path) -> None:
    usr_binfmt = tmp_path / "usr/lib/binfmt.d"
    usr_binfmt.mkdir(parents=True)
    (usr_binfmt / "appimage.conf").write_text(APPIMAGE_BINFMT_CONF, encoding="utf-8")

    etc_binfmt = tmp_path / "etc/binfmt.d"
    etc_binfmt.mkdir(parents=True)
    (etc_binfmt / "appimage.conf").symlink_to("/dev/null")

    assert appimage.scan(SystemContext(tmp_path)) is None


def test_appimage_binfmt_magic_type1_in_usr_lib(tmp_path: Path) -> None:
    usr_binfmt = tmp_path / "usr/lib/binfmt.d"
    usr_binfmt.mkdir(parents=True)
    (usr_binfmt / "99-custom.conf").write_text(
        ":custom-runner:M:8:AI\\x01::/usr/local/bin/my-runner:\n",
        encoding="utf-8",
    )

    mod = appimage.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.binfmt is True


@pytest.mark.nix_eval
def test_appimage_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "appimagelauncher").touch()

    binfmt_dir = tmp_path / "etc/binfmt.d"
    binfmt_dir.mkdir(parents=True)
    (binfmt_dir / "appimage.conf").write_text(APPIMAGE_BINFMT_CONF, encoding="utf-8")

    mod = appimage.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
