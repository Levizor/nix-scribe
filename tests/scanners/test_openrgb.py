from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.hardware.openrgb import openrgb
from nix_scribe.tools.eval import NixEvalResult

UNIT_CONTENT = """\
[Unit]
Description=OpenRGB SDK Server

[Service]
ExecStart=/usr/bin/openrgb --server

[Install]
WantedBy=multi-user.target
"""

DROPIN_CONTENT = """\
[Service]
ExecStart=
ExecStart=/usr/bin/openrgb --server --server-host 0.0.0.0 --server-port 6743 --profile gaming
"""


def _enable_openrgb(
    root: Path,
    unit_content: str = UNIT_CONTENT,
    dropin_content: str | None = None,
) -> None:
    unit_dir = root / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "openrgb.service"
    unit_file.write_text(unit_content, encoding="utf-8")

    wants_dir = root / "etc/systemd/system/multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "openrgb.service").symlink_to(
        "/usr/lib/systemd/system/openrgb.service"
    )

    if dropin_content is not None:
        dropin_dir = root / "etc/systemd/system/openrgb.service.d"
        dropin_dir.mkdir(parents=True, exist_ok=True)
        (dropin_dir / "override.conf").write_text(dropin_content, encoding="utf-8")


def test_openrgb_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.hardware.openrgb" in scanners


def test_openrgb_scanner_empty(tmp_path: Path) -> None:
    assert openrgb.scan(SystemContext(tmp_path)) is None


def test_openrgb_scanner_installed_but_disabled(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "openrgb.service").write_text(UNIT_CONTENT, encoding="utf-8")

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "openrgb").write_text("", encoding="utf-8")

    assert openrgb.scan(SystemContext(tmp_path)) is None


def test_openrgb_scanner_masked(tmp_path: Path) -> None:
    _enable_openrgb(tmp_path)
    mask_path = tmp_path / "etc/systemd/system/openrgb.service"
    mask_path.symlink_to("/dev/null")

    assert openrgb.scan(SystemContext(tmp_path)) is None


def test_openrgb_scanner_enabled_defaults(tmp_path: Path) -> None:
    _enable_openrgb(tmp_path)

    mod = openrgb.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.server_host is None
    assert mod.server_port is None
    assert mod.startupProfile is None
    assert mod.resolve_claims() == {"openrgb"}

    cfg = emit_config(mod, source="services.hardware.openrgb", prefix=mod.prefix)
    assert cfg.get(("services", "hardware", "openrgb", "enable")).value is True


def test_openrgb_scanner_dropin_overrides(tmp_path: Path) -> None:
    _enable_openrgb(tmp_path, dropin_content=DROPIN_CONTENT)

    mod = openrgb.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.server_host == "0.0.0.0"
    assert mod.server_port == 6743
    assert mod.startupProfile == "gaming"
    assert mod.resolve_claims() == {"openrgb"}

    cfg = emit_config(mod, source="services.hardware.openrgb", prefix=mod.prefix)
    assert cfg.get(("services", "hardware", "openrgb", "server", "host")).value == (
        "0.0.0.0"
    )
    assert cfg.get(("services", "hardware", "openrgb", "server", "port")).value == 6743
    assert cfg.get(("services", "hardware", "openrgb", "startupProfile")).value == (
        "gaming"
    )


def test_openrgb_scanner_equals_flags_and_short_profile(tmp_path: Path) -> None:
    unit_content = """\
[Service]
ExecStart=/usr/bin/openrgb --server --server-host=::1 --server-port=7000 -p night
"""
    _enable_openrgb(tmp_path, unit_content=unit_content)

    mod = openrgb.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.server_host == "::1"
    assert mod.server_port == 7000
    assert mod.startupProfile == "night"


def test_openrgb_scanner_ignores_invalid_port(tmp_path: Path) -> None:
    invalid_port_unit = """\
[Service]
ExecStart=/usr/bin/openrgb --server --server-port 99999 --server-host 127.0.0.1
"""
    _enable_openrgb(tmp_path, unit_content=invalid_port_unit)
    mod = openrgb.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.server_port is None
    assert mod.server_host == "127.0.0.1"


def test_openrgb_scanner_ignores_bad_quoting(tmp_path: Path) -> None:
    dropin_bad_quote = """\
[Service]
ExecStart=
ExecStart=/usr/bin/openrgb --server --profile "unterminated
"""
    _enable_openrgb(
        tmp_path, unit_content=UNIT_CONTENT, dropin_content=dropin_bad_quote
    )
    mod_bad = openrgb.scan(SystemContext(tmp_path))
    assert mod_bad is not None
    assert mod_bad.enable is True
    assert mod_bad.startupProfile is None


@pytest.mark.nix_eval
def test_openrgb_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_openrgb(tmp_path, dropin_content=DROPIN_CONTENT)

    mod = openrgb.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
