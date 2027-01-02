import logging
from pathlib import Path

import pytest

from nix_scribe.lib.config_reader import ConfigReader, collect_shadowed_files
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.kv import parse_kv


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

    reader = ConfigReader(
        SystemContext(tmp_path), parse_kv, suffix=".conf", normalize=True
    )
    assert reader.read_config("/etc/app.d") == {"FOO": "bar", "BAZ": 42}


def test_read_config_missing_and_symlink_loop_return_empty(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "loop_a").symlink_to("/etc/loop_b")
    (etc / "loop_b").symlink_to("/etc/loop_a")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv)
    with caplog.at_level(logging.WARNING):
        assert reader.read_config("/etc/does-not-exist.conf") == {}
        assert reader.read_config("/etc/loop_a") == {}
    assert "Failed to read" not in caplog.text


def test_read_config_handles_denial_sudo_and_strict_view(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "secret.conf").write_text("KEY=value\n", encoding="utf-8")

    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding=None: (_ for _ in ()).throw(PermissionError("denied")),
    )

    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    assert ConfigReader(ctx, parse_kv).read_config("/etc/secret.conf") == {}
    assert denied == ["/etc/secret.conf"]

    # Strict view propagates PermissionError directly without notifying on_permission_denied.
    denied.clear()
    with pytest.raises(PermissionError) as exc_info:
        ConfigReader(ctx.strict, parse_kv).read_config("/etc/secret.conf")
    assert exc_info.value.filename == "/etc/secret.conf"
    assert denied == []

    sudo_ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        sudo_ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="KEY=value\n"
        ),
    )
    assert ConfigReader(sudo_ctx, parse_kv).read_config("/etc/secret.conf") == {
        "KEY": "value"
    }


def test_read_config_directory_sudo_under_restricted_parent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    restricted_dir = tmp_path / "etc" / "polkit-1" / "rules.d"
    restricted_dir.mkdir(parents=True)
    (restricted_dir / "10-custom.conf").write_text("ALLOW=yes\n", encoding="utf-8")

    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding=None: (_ for _ in ()).throw(PermissionError("denied")),
    )

    ctx = SystemContext(tmp_path, use_sudo=True)

    def fake_run(cmd, text=False):
        from nix_scribe.lib.target_fs import _CommandError

        if cmd[:3] == ["sudo", "-n", "test"]:
            flag, target = cmd[3], cmd[4]
            if flag == "-d" and target.endswith("rules.d"):
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="")
            if flag in ("-e", "-f") and target.endswith("10-custom.conf"):
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="")
            raise _CommandError("", returncode=1)
        if cmd[:4] == ["sudo", "-n", "ls", "-1A"]:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="10-custom.conf\n"
            )
        if cmd[:3] == ["sudo", "-n", "cat"]:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="ALLOW=yes\n"
            )
        raise AssertionError(f"unexpected cmd: {cmd}")

    monkeypatch.setattr(ctx, "_run_command", fake_run)

    result = ConfigReader(ctx, parse_kv).read_config("/etc/polkit-1/rules.d")
    assert result == {"ALLOW": "yes"}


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

    reader = ConfigReader(
        SystemContext(tmp_path), parse_ini, suffix=".conf", normalize=True
    )
    with caplog.at_level(logging.WARNING):
        result = reader.read_config("/etc/app.d")

    assert result == {"General": {"Enabled": True}}
    assert "Failed to parse /etc/app.d/10-malformed.conf" in caplog.text


def test_collect_shadowed_files_precedence_and_lexicographical_order(
    tmp_path: Path,
) -> None:
    etc_d = tmp_path / "etc/foo.d"
    local_d = tmp_path / "usr/local/lib/foo.d"
    usr_d = tmp_path / "usr/lib/foo.d"
    for d in (etc_d, local_d, usr_d):
        d.mkdir(parents=True)

    (usr_d / "10-base.conf").write_text("A=usr\n")
    (usr_d / "20-shared.conf").write_text("B=usr\n")
    (usr_d / "30-late.conf").write_text("C=usr\n")
    (usr_d / "99-ignored.txt").write_text("X=1\n")

    (local_d / "20-shared.conf").write_text("B=local\n")
    (local_d / "25-local.conf").write_text("D=local\n")

    (etc_d / "20-shared.conf").write_text("B=etc\n")
    (etc_d / "15-etc.conf").write_text("E=etc\n")

    dirs = ["/etc/foo.d", "/usr/local/lib/foo.d", "/usr/lib/foo.d"]
    ctx = SystemContext(tmp_path)

    assert collect_shadowed_files(ctx, dirs, suffix=".conf") == [
        "/usr/lib/foo.d/10-base.conf",
        "/etc/foo.d/15-etc.conf",
        "/etc/foo.d/20-shared.conf",
        "/usr/local/lib/foo.d/25-local.conf",
        "/usr/lib/foo.d/30-late.conf",
    ]


def test_collect_shadowed_files_masks_and_broken_symlinks_shadow_lower_dirs(
    tmp_path: Path,
) -> None:
    etc_d = tmp_path / "etc/foo.d"
    usr_d = tmp_path / "usr/lib/foo.d"
    etc_d.mkdir(parents=True)
    usr_d.mkdir(parents=True)

    (usr_d / "10-masked.conf").write_text("A=vendor\n")
    (usr_d / "20-broken.conf").write_text("B=vendor\n")
    (usr_d / "30-dir.conf").write_text("C=vendor\n")
    (usr_d / "40-kept.conf").write_text("D=vendor\n")

    (etc_d / "10-masked.conf").symlink_to("/dev/null")
    (etc_d / "20-broken.conf").symlink_to("/etc/missing.conf")
    (etc_d / "30-dir.conf").mkdir()

    ctx = SystemContext(tmp_path)
    assert collect_shadowed_files(
        ctx, ["/etc/foo.d", "/usr/lib/foo.d"], suffix=".conf"
    ) == ["/usr/lib/foo.d/40-kept.conf"]


def test_read_shadowed_configs_merges_base_and_dropins(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    usr_lib = tmp_path / "usr/lib"
    etc_d = etc / "foo.d"
    usr_d = usr_lib / "foo.d"
    etc_d.mkdir(parents=True)
    usr_d.mkdir(parents=True)

    (usr_lib / "foo.conf").write_text("A=usr_base\nB=usr_base\n")
    (etc / "foo.conf").write_text("A=etc_base\nC=etc_base\n")
    (usr_d / "10-vendor.conf").write_text("A=10_vendor\nD=10_vendor\n")
    (etc_d / "20-local.conf").write_text("D=20_local\nE=20_local\n")
    (usr_d / "30-after.conf").write_text("E=30_after\n")
    (etc_d / "99-skip.txt").write_text("E=ignored\n")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv, suffix=".conf")
    result = reader.read_shadowed_configs(
        ["/etc/foo.d", "/usr/lib/foo.d"],
        base_files=["/etc/foo.conf", "/usr/lib/foo.conf"],
    )

    assert result == {
        "A": "10_vendor",
        "C": "etc_base",
        "D": "20_local",
        "E": "30_after",
    }


def test_read_shadowed_configs_falls_back_to_lower_base_file(tmp_path: Path) -> None:
    usr_lib = tmp_path / "usr/lib"
    usr_lib.mkdir(parents=True)
    (usr_lib / "foo.conf").write_text("PORT=8080\n")

    reader = ConfigReader(
        SystemContext(tmp_path), parse_kv, suffix=".conf", normalize=True
    )
    result = reader.read_shadowed_configs(
        ["/etc/foo.d", "/usr/lib/foo.d"],
        base_files=["/etc/foo.conf", "/usr/lib/foo.conf"],
    )

    assert result == {"PORT": 8080}


def test_read_shadowed_configs_masked_base_file_skips_lower_bases(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    usr_lib = tmp_path / "usr/lib"
    usr_d = usr_lib / "foo.d"
    etc.mkdir(parents=True)
    usr_d.mkdir(parents=True)

    (usr_lib / "foo.conf").write_text("FROM_BASE=true\n")
    (etc / "foo.conf").symlink_to("/dev/null")
    (usr_d / "10-dropin.conf").write_text("FROM_DROPIN=true\n")

    reader = ConfigReader(
        SystemContext(tmp_path), parse_kv, suffix=".conf", normalize=True
    )
    result = reader.read_shadowed_configs(
        ["/etc/foo.d", "/usr/lib/foo.d"],
        base_files=["/etc/foo.conf", "/usr/lib/foo.conf"],
    )

    assert result == {"FROM_DROPIN": True}


def test_read_shadowed_configs_skips_malformed_dropin(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    etc_d = tmp_path / "etc/app.d"
    usr_d = tmp_path / "usr/lib/app.d"
    etc_d.mkdir(parents=True)
    usr_d.mkdir(parents=True)

    (usr_d / "10-base.conf").write_text("[Main]\nMode=auto\n")
    (etc_d / "20-bad.conf").write_text("not_in_any_section=1\n")
    (etc_d / "30-good.conf").write_text("[Main]\nPort=9000\n")

    reader = ConfigReader(
        SystemContext(tmp_path), parse_ini, suffix=".conf", normalize=True
    )
    with caplog.at_level(logging.WARNING):
        result = reader.read_shadowed_configs(["/etc/app.d", "/usr/lib/app.d"])

    assert result == {"Main": {"Mode": "auto", "Port": 9000}}
    assert "Failed to parse /etc/app.d/20-bad.conf" in caplog.text


def test_read_first_returns_highest_precedence_file(tmp_path: Path) -> None:
    usr = tmp_path / "usr/lib"
    etc = tmp_path / "etc"
    usr.mkdir(parents=True)
    etc.mkdir(parents=True)
    (usr / "app.conf").write_text("MODE=vendor\n")
    (etc / "app.conf").write_text("MODE=local\n")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv)
    assert reader.read_first(["/etc/app.conf", "/usr/lib/app.conf"]) == {
        "MODE": "local"
    }
    assert reader.read_first(["/etc/missing.conf", "/usr/lib/app.conf"]) == {
        "MODE": "vendor"
    }
    assert reader.read_first(["/etc/missing.conf"]) == {}


def test_read_shadowed_configs_broken_base_symlink_and_missing_dirs(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    usr_lib = tmp_path / "usr/lib"
    etc.mkdir(parents=True)
    usr_lib.mkdir(parents=True)

    (usr_lib / "foo.conf").write_text("FROM_BASE=true\n")
    (etc / "foo.conf").symlink_to("/etc/missing-target.conf")

    reader = ConfigReader(SystemContext(tmp_path), parse_kv, suffix=".conf")
    assert (
        reader.read_shadowed_configs(
            ["/etc/missing.d", "/usr/lib/missing.d"],
            base_files=["/etc/foo.conf", "/usr/lib/foo.conf"],
        )
        == {}
    )


def test_config_reader_defaults_to_raw_and_ignores_non_finite_floats(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "vals.conf").write_text(
        "MODE=0\nUID=1000\nINF=inf\nNAN=nan\nPI=3.14\n", encoding="utf-8"
    )

    raw = ConfigReader(SystemContext(tmp_path), parse_kv).read_config("/etc/vals.conf")
    assert raw == {
        "MODE": "0",
        "UID": "1000",
        "INF": "inf",
        "NAN": "nan",
        "PI": "3.14",
    }

    normalized = ConfigReader(
        SystemContext(tmp_path), parse_kv, normalize=True
    ).read_config("/etc/vals.conf")
    assert normalized == {
        "MODE": 0,
        "UID": 1000,
        "INF": "inf",
        "NAN": "nan",
        "PI": 3.14,
    }


def test_read_shadowed_configs_unreadable_etc_does_not_fall_through_to_usr_lib(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    etc_file = tmp_path / "etc" / "app.conf"
    usr_file = tmp_path / "usr" / "lib" / "app.conf"
    etc_file.parent.mkdir(parents=True)
    usr_file.parent.mkdir(parents=True)
    etc_file.write_text("MODE=restricted\n", encoding="utf-8")
    usr_file.write_text("MODE=vendor\n", encoding="utf-8")

    real_lstat = Path.lstat

    def deny_etc(self: Path):
        if self == etc_file:
            raise PermissionError("denied")
        return real_lstat(self)

    monkeypatch.setattr(Path, "lstat", deny_etc)

    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    result = ConfigReader(ctx, parse_kv).read_shadowed_configs(
        [], base_files=["/etc/app.conf", "/usr/lib/app.conf"]
    )
    assert result == {}
    assert denied == ["/etc/app.conf"]
