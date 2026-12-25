from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.fprintd import fprintd
from nix_scribe.tools.eval import NixEvalResult


def _write_unit(tmp_path: Path, unit_name: str) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit_name).write_text(
        f"[Unit]\nDescription={unit_name}\n", encoding="utf-8"
    )


def _mask_unit(tmp_path: Path, unit_name: str) -> None:
    target_dir = tmp_path / "etc/systemd/system"
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / unit_name).symlink_to("/dev/null")


def _write_tod_driver(tmp_path: Path, rel_dir: str, filename: str) -> None:
    driver_dir = tmp_path / rel_dir
    driver_dir.mkdir(parents=True, exist_ok=True)
    (driver_dir / filename).write_bytes(b"\x7fELF")


def test_fprintd_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.fprintd" in scanners


def test_fprintd_empty_and_static_unit(tmp_path: Path) -> None:
    assert fprintd.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "fprintd.service")
    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"fprintd"}

    cfg = emit_config(mod, source="services.fprintd", prefix=mod.prefix)
    assert cfg.get(("services", "fprintd", "enable")).value is True


def test_fprintd_ignores_config_without_unit(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True, exist_ok=True)
    (etc_dir / "fprintd.conf").write_text("[storage]\ntype=file\n", encoding="utf-8")

    assert fprintd.scan(SystemContext(tmp_path)) is None


def test_fprintd_masked_unit_returns_none(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _mask_unit(tmp_path, "fprintd.service")

    assert fprintd.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    ("rel_dir", "filename", "expected_pkg"),
    [
        (
            "usr/lib/x86_64-linux-gnu/libfprint-2/tod-1",
            "libfprint-2-tod-1-broadcom-cv3plus.so",
            "libfprint-2-tod1-broadcom-cv3plus",
        ),
        (
            "usr/lib/x86_64-linux-gnu/libfprint-2/tod-1",
            "libfprint-2-tod-1-broadcom.so",
            "libfprint-2-tod1-broadcom",
        ),
        (
            "usr/lib/libfprint-2/tod-1",
            "libfprint-2-tod1-elan.so",
            "libfprint-2-tod1-elan",
        ),
        (
            "usr/lib64/libfprint-2/tod-1",
            "libfprint-tod-goodix-550a-0.0.9.so",
            "libfprint-2-tod1-goodix-550a",
        ),
        (
            "usr/lib/x86_64-linux-gnu/libfprint-2/tod-1",
            "libfprint-tod-goodix-53xc-0.0.6.so",
            "libfprint-2-tod1-goodix",
        ),
        (
            "usr/lib/libfprint-2/tod-1",
            "libfprint-tod-vfs009x.so",
            "libfprint-2-tod1-vfs0090",
        ),
    ],
)
def test_fprintd_detects_known_tod_drivers(
    tmp_path: Path, rel_dir: str, filename: str, expected_pkg: str
) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _write_tod_driver(tmp_path, rel_dir, filename)

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.tod is not None
    assert mod.tod.enable is True
    assert mod.tod.driver.code == f"pkgs.{expected_pkg}"
    assert mod.resolve_claims() == {"fprintd", "fprintd-tod", expected_pkg}

    cfg = emit_config(mod, source="services.fprintd", prefix=mod.prefix)
    assert cfg.get(("services", "fprintd", "tod", "enable")).value is True
    driver_entry = cfg.get(("services", "fprintd", "tod", "driver"))
    assert driver_entry.value.code == f"pkgs.{expected_pkg}"
    assert "pkgs" in driver_entry.arguments


def test_fprintd_skips_unknown_tod_driver(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _write_tod_driver(
        tmp_path,
        "usr/lib/libfprint-2/tod-1",
        "libfprint-tod-unknown-vendor.so",
    )

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.tod is None
    assert mod.resolve_claims() == {"fprintd"}


def test_fprintd_deduplicates_symlinked_lib64(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _write_tod_driver(tmp_path, "usr/lib/libfprint-2/tod-1", "libfprint-tod-vfs009x.so")
    (tmp_path / "usr/lib64").symlink_to("lib")

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.tod is not None
    assert mod.tod.driver.code == "pkgs.libfprint-2-tod1-vfs0090"


@pytest.mark.nix_eval
def test_fprintd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "fprintd.service")

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_fprintd_tod_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _write_tod_driver(
        tmp_path,
        "usr/lib/x86_64-linux-gnu/libfprint-2/tod-1",
        "libfprint-tod-goodix-53xc-0.0.6.so",
    )

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None

    cfg = emit_config(mod, source="services.fprintd", prefix=mod.prefix)
    # OEM TOD driver packages are unfree; enable allowUnfree for toplevel eval.
    cfg.set_option(("nixpkgs", "config", "allowUnfree"), True, source="test")
    assert assert_nix_evaluates(cfg).ok
