import logging
from pathlib import Path

import pytest

from nix_scribe.lib.context import ElevationRequest, SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader


def test_read_config_skips_non_utf8_single_file(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "bad.conf").write_bytes(b"\xff\xfe\x00\x80")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv)
    assert reader.read_config("/etc/bad.conf") == {}


def test_read_config_skips_unreadable_file_in_directory(tmp_path: Path) -> None:
    conf_d = tmp_path / "etc" / "app.d"
    conf_d.mkdir(parents=True)
    (conf_d / "10-good.conf").write_text("FOO=bar\n", encoding="utf-8")
    (conf_d / "20-binary.conf").write_bytes(b"\xff\xfe\x00\x80")
    (conf_d / "30-override.conf").write_text("BAZ=42\n", encoding="utf-8")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv, suffix=".conf")
    assert reader.read_config("/etc/app.d") == {"FOO": "bar", "BAZ": 42}


def test_read_config_missing_and_symlink_loop_return_empty(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "loop_a").symlink_to("/etc/loop_b")
    (etc / "loop_b").symlink_to("/etc/loop_a")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv)
    assert reader.read_config("/etc/does-not-exist.conf") == {}
    assert reader.read_config("/etc/loop_a") == {}


def test_read_config_propagates_elevation_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "secret.conf").write_text("KEY=value\n", encoding="utf-8")

    ctx = SystemContext(tmp_path, use_sudo=False)
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding=None: (_ for _ in ()).throw(PermissionError("denied")),
    )

    reader = ConfigReader(ctx, parse_kv)
    with pytest.raises(ElevationRequest):
        reader.read_config("/etc/secret.conf")


def test_read_config_skips_malformed_single_file(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "malformed.conf").write_text("no_section_header=true\n", encoding="utf-8")

    reader = ConfigReader(SystemContext(tmp_path), parse_ini)
    with caplog.at_level(logging.WARNING):
        result = reader.read_config("/etc/malformed.conf")

    assert result == {}
    assert "Failed to parse /etc/malformed.conf" in caplog.text


def test_read_config_skips_malformed_file_in_directory(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    conf_d = tmp_path / "etc" / "app.d"
    conf_d.mkdir(parents=True)
    (conf_d / "10-malformed.conf").write_text(
        "no_section_header=true\n", encoding="utf-8"
    )
    (conf_d / "20-valid.conf").write_text("[General]\nEnabled=true\n", encoding="utf-8")

    reader = ConfigReader(SystemContext(tmp_path), parse_ini, suffix=".conf")
    with caplog.at_level(logging.WARNING):
        result = reader.read_config("/etc/app.d")

    assert result == {"General": {"Enabled": True}}
    assert "Failed to parse /etc/app.d/10-malformed.conf" in caplog.text
