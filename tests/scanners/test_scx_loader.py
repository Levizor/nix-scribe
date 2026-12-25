from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.scx_loader import scx_loader
from nix_scribe.tools.eval import NixEvalResult

SAMPLE_CONFIG = """\
default_sched = "scx_bpfland"
default_mode = "Gaming"

[scheds.scx_bpfland]
auto_mode = ["-m", "auto"]
gaming_mode = ["-m", "all"]
"""


def _enable_service(root: Path, unit: str = "scx_loader.service") -> None:
    unit_file = root / "usr" / "lib" / "systemd" / "system" / unit
    unit_file.parent.mkdir(parents=True, exist_ok=True)
    unit_file.write_text("[Unit]\nDescription=SCX Loader\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_scx_loader_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.scx-loader" in scanners


def test_scx_loader_empty_root(tmp_path: Path) -> None:
    assert scx_loader.scan(SystemContext(tmp_path)) is None


def test_scx_loader_config_without_enabled_service(tmp_path: Path) -> None:
    conf = tmp_path / "etc" / "scx_loader.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text(SAMPLE_CONFIG, encoding="utf-8")

    assert scx_loader.scan(SystemContext(tmp_path)) is None


def test_scx_loader_enabled_without_config(tmp_path: Path) -> None:
    _enable_service(tmp_path)

    mod = scx_loader.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config == {}
    assert mod.resolve_claims() == {"scx-loader", "scx.rustscheds"}

    cfg = emit_config(mod, source="services.scx-loader", prefix=mod.prefix)
    assert cfg.get(("services", "scx-loader", "enable")).value is True
    assert cfg.get(("services", "scx-loader", "config")) is None


def test_scx_loader_reads_etc_scx_loader_toml(tmp_path: Path) -> None:
    _enable_service(tmp_path)
    conf = tmp_path / "etc" / "scx_loader.toml"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(SAMPLE_CONFIG, encoding="utf-8")

    mod = scx_loader.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config["default_sched"] == "scx_bpfland"
    assert mod.config["default_mode"] == "Gaming"
    assert mod.config["scheds"]["scx_bpfland"]["gaming_mode"] == ["-m", "all"]

    cfg = emit_config(mod, source="services.scx-loader", prefix=mod.prefix)
    assert cfg.get(("services", "scx-loader", "config", "default_sched")).value == (
        "scx_bpfland"
    )


def test_scx_loader_prefers_subdir_config_over_flat_file(tmp_path: Path) -> None:
    _enable_service(tmp_path)

    flat = tmp_path / "etc" / "scx_loader.toml"
    flat.parent.mkdir(parents=True, exist_ok=True)
    flat.write_text('default_sched = "scx_lavd"\n', encoding="utf-8")

    preferred = tmp_path / "etc" / "scx_loader" / "config.toml"
    preferred.parent.mkdir(parents=True)
    preferred.write_text('default_sched = "scx_cosmos"\n', encoding="utf-8")

    mod = scx_loader.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.config == {"default_sched": "scx_cosmos"}


@pytest.mark.nix_eval
def test_scx_loader_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_service(tmp_path)
    conf = tmp_path / "etc" / "scx_loader" / "config.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text(SAMPLE_CONFIG, encoding="utf-8")

    mod = scx_loader.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
