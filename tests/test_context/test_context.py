import os
import stat
import subprocess
from pathlib import Path

import pytest

from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv


@pytest.fixture
def context(tmp_path: Path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/bash\n", encoding="utf-8"
    )
    (tmp_path / "usr" / "bin").mkdir(parents=True)
    (tmp_path / "usr" / "bin" / "bash").write_text("", encoding="utf-8")
    return SystemContext(tmp_path)


def test_root_path(context, tmp_path: Path):
    assert context.root_path("/etc/passwd") == tmp_path / "etc/passwd"
    assert context.root_path("usr/bin/bash") == tmp_path / "usr/bin/bash"


def test_path_exists(context):
    assert context.path_exists("/etc/passwd") is True
    assert context.path_exists("/nonexistent") is False


def test_path_exists_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(args=cmd, returncode=0),
    )
    assert ctx.path_exists("protected_file") is True

    def fail_run(cmd, text=False):
        raise RuntimeError("test -e failed")

    monkeypatch.setattr(ctx, "_run_command", fail_run)
    assert ctx.path_exists("protected_file") is False


def test_path_exists_permission_denied_and_strict_view(monkeypatch, tmp_path):
    from nix_scribe.lib.target_fs import TargetFS

    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )

    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    assert ctx.path_exists("protected_file") is False
    assert denied == ["protected_file"]

    # Strict view raises PermissionError without firing on_permission_denied.
    denied.clear()
    assert isinstance(ctx.strict, TargetFS)
    assert not hasattr(ctx.strict, "firewall")
    assert not hasattr(ctx.strict, "packages")
    with pytest.raises(PermissionError) as exc_info:
        ctx.strict.path_exists("protected_file")
    assert exc_info.value.filename == "protected_file"
    assert denied == []

    # With use_sudo=True, both ctx and ctx.strict fall back to sudo -n.
    sudo_ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=""
        ),
    )
    assert sudo_ctx.path_exists("protected_file") is True
    assert sudo_ctx.strict.path_exists("protected_file") is True


def test_is_symlink_permission_denied_notifies_and_strict_raises(monkeypatch, tmp_path):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "lstat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.is_symlink("protected_link") is False
    assert denied == ["protected_link"]

    denied.clear()
    with pytest.raises(PermissionError) as exc_info:
        ctx.strict.is_symlink("protected_link")
    assert exc_info.value.filename == "protected_link"
    assert denied == []


def test_find_executable_path(context):
    bash_path = context.find_executable_path("bash")
    assert bash_path is not None
    assert bash_path.endswith("/bin/bash")

    assert context.find_executable_path("nonexistent-binary") is None


def test_is_symlink(tmp_path):
    link = tmp_path / "link.txt"
    target = tmp_path / "target.txt"
    target.write_text("hello")
    link.symlink_to(target)

    ctx = SystemContext(tmp_path)
    assert ctx.is_symlink("link.txt") is True
    assert ctx.is_symlink("target.txt") is False
    assert ctx.is_symlink("nonexistent") is False


def test_is_symlink_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        Path,
        "lstat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(args=cmd, returncode=0),
    )
    assert ctx.is_symlink("protected_link") is True

    def fail_run(cmd, text=False):
        raise RuntimeError("test -h failed")

    monkeypatch.setattr(ctx, "_run_command", fail_run)
    assert ctx.is_symlink("protected_link") is False


def test_readlink(tmp_path):
    link = tmp_path / "link.txt"
    target = tmp_path / "target.txt"
    target.write_text("hello")
    link.symlink_to("target.txt")

    ctx = SystemContext(tmp_path)
    assert ctx.readlink("link.txt") == "target.txt"


def test_readlink_nonexistent(tmp_path):
    ctx = SystemContext(tmp_path)
    assert ctx.readlink("nonexistent.txt") is None


def test_readlink_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        "os.readlink",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="/usr/lib/systemd/system/foo.service\n"
        ),
    )
    assert ctx.readlink("protected_link") == "/usr/lib/systemd/system/foo.service"


def test_readlink_sudo_failure(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        "os.readlink",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )

    def fail_run(cmd, text=False):
        raise RuntimeError("command failed")

    monkeypatch.setattr(ctx, "_run_command", fail_run)
    assert ctx.readlink("protected_link") is None


def test_readlink_permission_denied_records_denial(monkeypatch, tmp_path):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    monkeypatch.setattr(
        "os.readlink",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.readlink("protected_link") is None
    assert denied == ["protected_link"]

    with pytest.raises(PermissionError) as exc_info:
        ctx.strict.readlink("protected_link")
    assert exc_info.value.filename == "protected_link"


def test_readlink_recursive(tmp_path):
    (tmp_path / "a").symlink_to("b")
    (tmp_path / "b").symlink_to("c")
    (tmp_path / "c").write_text("final")

    ctx = SystemContext(tmp_path)
    assert ctx.readlink("a", recursive=True) == "c"


def test_readlink_loop(tmp_path):
    (tmp_path / "a").symlink_to("b")
    (tmp_path / "b").symlink_to("a")

    ctx = SystemContext(tmp_path)
    assert ctx.readlink("a", recursive=True) is None


def test_list_directory_full_paths(tmp_path):
    d = tmp_path / "etc/testdir"
    d.mkdir(parents=True)
    (d / "a.txt").write_text("a")
    (d / "b.txt").write_text("b")

    ctx = SystemContext(tmp_path)
    entries = ctx.list_directory("/etc/testdir")
    assert entries == ["a.txt", "b.txt"]

    full_entries = ctx.list_directory("/etc/testdir", full_paths=True)
    assert full_entries == ["/etc/testdir/a.txt", "/etc/testdir/b.txt"]


def test_read_file_bytes(tmp_path):
    f = tmp_path / "data.bin"
    f.write_bytes(b"\xde\xad\xbe\xef")

    ctx = SystemContext(tmp_path)
    assert ctx.read_file_bytes("data.bin") == b"\xde\xad\xbe\xef"


def test_read_file_bytes_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=b"\xca\xfe"
        ),
    )
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.read_file_bytes("protected.bin") == b"\xca\xfe"


def test_read_file_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="root text content\n"
        ),
    )
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding=None: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.read_file("protected.txt") == "root text content\n"


def test_list_directory_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    recorded_cmd = []

    def mock_run(cmd, text=False):
        recorded_cmd.extend(cmd)
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=".hidden\nfile1.txt\n"
        )

    monkeypatch.setattr(ctx, "_run_command", mock_run)
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.list_directory("protected_dir") == [".hidden", "file1.txt"]
    assert recorded_cmd == [
        "sudo",
        "-n",
        "ls",
        "-1A",
        str(ctx.root_path("protected_dir")),
    ]


def test_read_file_bytes_permission_denied_notifies_and_strict_raises(
    monkeypatch, tmp_path
):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.read_file_bytes("protected1.bin") is None
    assert ctx.read_file_bytes("protected2.bin") is None
    assert denied == ["protected1.bin", "protected2.bin"]
    assert ctx.use_sudo is False

    with pytest.raises(PermissionError) as exc_info:
        ctx.strict.read_file_bytes("protected1.bin")
    assert exc_info.value.filename == "protected1.bin"


def test_open_sqlite(tmp_path):
    import sqlite3

    db_file = tmp_path / "test.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE users (name TEXT)")
    conn.execute("INSERT INTO users VALUES ('alice')")
    conn.commit()
    conn.close()

    ctx = SystemContext(tmp_path)
    with ctx.open_sqlite("test.db") as read_conn:
        cursor = read_conn.cursor()
        cursor.execute("SELECT name FROM users")
        assert cursor.fetchall() == [("alice",)]


def test_root_path_clamps_parent_traversal(tmp_path):
    ctx = SystemContext(tmp_path)
    assert ctx.root_path("/../../etc/passwd") == tmp_path / "etc/passwd"
    assert ctx.root_path("/") == tmp_path


def test_absolute_symlink_confined_to_root(tmp_path):
    usr_lib = tmp_path / "usr/lib"
    usr_lib.mkdir(parents=True)
    (usr_lib / "os-release").write_text('ID=ubuntu\nPRETTY_NAME="Ubuntu Test"\n')

    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "os-release").symlink_to("/usr/lib/os-release")

    ctx = SystemContext(tmp_path)
    assert ctx.path_exists("/etc/os-release") is True
    assert ctx.is_symlink("/etc/os-release") is True
    assert ctx.readlink("/etc/os-release") == "/usr/lib/os-release"
    assert "ID=ubuntu" in ctx.read_file("/etc/os-release")
    assert b"ID=ubuntu" in ctx.read_file_bytes("/etc/os-release")
    assert ctx.os_info["ID"] == "ubuntu"


def test_dangling_absolute_symlink_does_not_escape_to_host(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    # Points to a path that exists on the Linux host, but NOT inside tmp_path.
    (etc / "host-escape").symlink_to("/etc/passwd")

    ctx = SystemContext(tmp_path)
    assert ctx.is_symlink("/etc/host-escape") is True
    assert ctx.readlink("/etc/host-escape") == "/etc/passwd"
    assert ctx.path_exists("/etc/host-escape") is False
    assert ctx.read_file("/etc/host-escape") is None


def test_relative_symlink_parent_traversal_clamped_to_root(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "escape").symlink_to("../../../../../etc/passwd")

    ctx = SystemContext(tmp_path)
    assert ctx.path_exists("/etc/escape") is False

    (etc / "passwd").write_text("guest-passwd\n")
    assert ctx.path_exists("/etc/escape") is True
    assert ctx.read_file("/etc/escape") == "guest-passwd\n"


def test_intermediate_symlinked_directory_usrmerge(tmp_path):
    usr_bin = tmp_path / "usr/bin"
    usr_bin.mkdir(parents=True)
    (usr_bin / "bash").write_text("guest-bash")
    (usr_bin / "sh").symlink_to("/usr/bin/bash")
    (tmp_path / "bin").symlink_to("/usr/bin")

    usr_lib_systemd = tmp_path / "usr/lib/systemd/system"
    usr_lib_systemd.mkdir(parents=True)
    (usr_lib_systemd / "demo.service").write_text("[Unit]\n")
    (tmp_path / "lib").symlink_to("/usr/lib")

    ctx = SystemContext(tmp_path)
    assert ctx.path_exists("/bin/sh") is True
    assert ctx.is_symlink("/bin/sh") is True
    assert ctx.readlink("/bin/sh") == "/usr/bin/bash"
    assert ctx.read_file("/bin/sh") == "guest-bash"
    assert ctx.list_directory("/lib/systemd/system") == ["demo.service"]


def test_chained_absolute_symlinks_executable_alternatives(tmp_path):
    usr_bin = tmp_path / "usr/bin"
    etc_alt = tmp_path / "etc/alternatives"
    usr_bin.mkdir(parents=True)
    etc_alt.mkdir(parents=True)

    (usr_bin / "vim.basic").write_text("vim-binary")
    (etc_alt / "vim").symlink_to("/usr/bin/vim.basic")
    (usr_bin / "vim").symlink_to("/etc/alternatives/vim")

    ctx = SystemContext(tmp_path)
    found = ctx.find_executable_path("vim")
    assert found is not None
    assert found.endswith("/usr/bin/vim")
    assert ctx.read_file("/usr/bin/vim") == "vim-binary"


def test_config_reader_follows_symlinked_directory_inside_root(tmp_path):
    share_dir = tmp_path / "usr/share/app.d"
    share_dir.mkdir(parents=True)
    (share_dir / "10-base.conf").write_text("PORT=8080\n")

    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "app.d").symlink_to("/usr/share/app.d")

    ctx = SystemContext(tmp_path)
    reader = ConfigReader(ctx, parse_kv, normalize=True)
    assert reader.read_config("/etc/app.d") == {"PORT": 8080}


def test_symlink_loop_handled_safely(tmp_path):
    (tmp_path / "a").symlink_to("/b")
    (tmp_path / "b").symlink_to("/a")

    ctx = SystemContext(tmp_path)
    assert ctx.is_symlink("/a") is True
    assert ctx.path_exists("/a") is False
    assert ctx.list_directory("/a") == []
    assert ctx.read_file("/a") is None


def test_open_sqlite_through_absolute_symlink_dir(tmp_path):
    import sqlite3

    sysimage_rpm = tmp_path / "usr/lib/sysimage/rpm"
    sysimage_rpm.mkdir(parents=True)
    db_file = sysimage_rpm / "rpmdb.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE pkgs (name TEXT)")
    conn.execute("INSERT INTO pkgs VALUES ('chrony')")
    conn.commit()
    conn.close()

    var_lib = tmp_path / "var/lib"
    var_lib.mkdir(parents=True)
    (var_lib / "rpm").symlink_to("/usr/lib/sysimage/rpm")

    ctx = SystemContext(tmp_path)
    with ctx.open_sqlite("/var/lib/rpm/rpmdb.sqlite") as read_conn:
        assert read_conn.execute("SELECT name FROM pkgs").fetchall() == [("chrony",)]


def test_is_masked_direct_dev_null(tmp_path):
    systemd_dir = tmp_path / "etc/systemd/system"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "abs.service").symlink_to("/dev/null")
    (systemd_dir / "rel.service").symlink_to("../../../dev/null")

    ctx = SystemContext(tmp_path)
    assert ctx.is_masked("/etc/systemd/system/abs.service") is True
    assert ctx.is_masked("etc/systemd/system/abs.service") is True
    assert ctx.is_masked("/etc/systemd/system/rel.service") is True
    assert ctx.is_masked("etc/systemd/system/rel.service") is True


def test_is_masked_chained_symlink_to_dev_null(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "mid").symlink_to("/dev/null")
    (etc / "head").symlink_to("mid")

    ctx = SystemContext(tmp_path)
    assert ctx.is_masked("/etc/head") is True


def test_is_masked_non_masked_paths(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "regular.conf").write_text("content")
    (etc / "normal.conf").symlink_to("/etc/regular.conf")
    (etc / "fake-null").symlink_to("dev/null")
    (etc / "loop-a").symlink_to("loop-b")
    (etc / "loop-b").symlink_to("loop-a")

    ctx = SystemContext(tmp_path)
    assert ctx.is_masked("/etc/regular.conf") is False
    assert ctx.is_masked("/etc/normal.conf") is False
    assert ctx.is_masked("/etc/fake-null") is False
    assert ctx.is_masked("/etc/loop-a") is False
    assert ctx.is_masked("/etc/nonexistent") is False


def test_stat(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    regular = etc / "test.conf"
    regular.write_text("hello")
    (etc / "link-to-file").symlink_to("/etc/test.conf")
    (etc / "broken-link").symlink_to("/etc/missing")
    (etc / "loop-a").symlink_to("/etc/loop-b")
    (etc / "loop-b").symlink_to("/etc/loop-a")

    ctx = SystemContext(tmp_path)

    file_st = ctx.stat("/etc/test.conf")
    assert isinstance(file_st, os.stat_result)
    assert stat.S_ISREG(file_st.st_mode)
    assert file_st.st_size == 5

    dir_st = ctx.stat("/etc")
    assert isinstance(dir_st, os.stat_result)
    assert stat.S_ISDIR(dir_st.st_mode)

    link_st = ctx.stat("/etc/link-to-file")
    assert isinstance(link_st, os.stat_result)
    assert stat.S_ISREG(link_st.st_mode)
    assert link_st.st_size == 5

    assert ctx.stat("/etc/broken-link") is None
    assert ctx.stat("/etc/nonexistent") is None
    assert ctx.stat("/etc/loop-a") is None


def test_is_dir(tmp_path):
    etc = tmp_path / "etc"
    sub = etc / "conf.d"
    sub.mkdir(parents=True)
    (etc / "file.conf").write_text("x")
    (etc / "link-dir").symlink_to("/etc/conf.d")
    (etc / "broken-link").symlink_to("/etc/missing")
    (etc / "loop-a").symlink_to("/etc/loop-b")
    (etc / "loop-b").symlink_to("/etc/loop-a")

    ctx = SystemContext(tmp_path)
    assert ctx.is_dir("/etc/conf.d") is True
    assert ctx.is_dir("/etc/link-dir") is True
    assert ctx.is_dir("/etc/file.conf") is False
    assert ctx.is_dir("/etc/broken-link") is False
    assert ctx.is_dir("/etc/nonexistent") is False
    assert ctx.is_dir("/etc/loop-a") is False


def test_is_file(tmp_path):
    etc = tmp_path / "etc"
    sub = etc / "conf.d"
    sub.mkdir(parents=True)
    (etc / "file.conf").write_text("x")
    (etc / "link-file").symlink_to("/etc/file.conf")
    (etc / "broken-link").symlink_to("/etc/missing")
    (etc / "loop-a").symlink_to("/etc/loop-b")
    (etc / "loop-b").symlink_to("/etc/loop-a")

    ctx = SystemContext(tmp_path)
    assert ctx.is_file("/etc/file.conf") is True
    assert ctx.is_file("/etc/link-file") is True
    assert ctx.is_file("/etc/conf.d") is False
    assert ctx.is_file("/etc/broken-link") is False
    assert ctx.is_file("/etc/nonexistent") is False
    assert ctx.is_file("/etc/loop-a") is False


def test_is_dir_and_is_file_sudo(monkeypatch, tmp_path):
    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    seen_cmds: list[list[str]] = []

    def ok_run(cmd, text=False):
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(ctx, "_run_command", ok_run)
    assert ctx.is_dir("protected_dir") is True
    assert ctx.is_file("protected_file") is True
    assert seen_cmds == [
        ["sudo", "-n", "test", "-d", str(tmp_path / "protected_dir")],
        ["sudo", "-n", "test", "-f", str(tmp_path / "protected_file")],
    ]

    def fail_run(cmd, text=False):
        raise RuntimeError("test failed")

    monkeypatch.setattr(ctx, "_run_command", fail_run)
    assert ctx.is_dir("protected_dir") is False
    assert ctx.is_file("protected_file") is False


def test_is_dir_and_is_file_permission_denied(monkeypatch, tmp_path):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    assert ctx.is_dir("protected_dir") is False
    assert ctx.is_file("protected_file") is False
    assert denied == ["protected_dir", "protected_file"]

    with pytest.raises(PermissionError):
        ctx.strict.is_dir("protected_dir")
    with pytest.raises(PermissionError):
        ctx.strict.is_file("protected_file")


def test_is_setuid(tmp_path):
    usr_bin = tmp_path / "usr/bin"
    usr_bin.mkdir(parents=True)

    suid_bin = usr_bin / "sudo"
    suid_bin.write_text("#!/bin/sh\n")
    suid_bin.chmod(0o4755)

    (usr_bin / "sudo-link").symlink_to("/usr/bin/sudo")

    normal_bin = usr_bin / "echo"
    normal_bin.write_text("#!/bin/sh\n")
    normal_bin.chmod(0o755)

    (usr_bin / "broken-link").symlink_to("/usr/bin/missing")
    (usr_bin / "loop-a").symlink_to("/usr/bin/loop-b")
    (usr_bin / "loop-b").symlink_to("/usr/bin/loop-a")

    ctx = SystemContext(tmp_path)
    assert ctx.is_setuid("/usr/bin/sudo") is True
    assert ctx.is_setuid("/usr/bin/sudo-link") is True
    assert ctx.is_setuid("/usr/bin/echo") is False
    assert ctx.is_setuid("/usr/bin") is False
    assert ctx.is_setuid("/usr/bin/nonexistent") is False
    assert ctx.is_setuid("/usr/bin/broken-link") is False
    assert ctx.is_setuid("/usr/bin/loop-a") is False


def test_list_files_filters_and_sorts(tmp_path):
    conf_d = tmp_path / "etc/foo.d"
    conf_d.mkdir(parents=True)
    (conf_d / "20-b.conf").write_text("b")
    (conf_d / "10-a.conf").write_text("a")
    (conf_d / "30-readme.txt").write_text("readme")
    (conf_d / "subdir.conf").mkdir()

    target = tmp_path / "usr/share/foo/extra.conf"
    target.parent.mkdir(parents=True)
    target.write_text("extra")
    (conf_d / "15-link.conf").symlink_to("/usr/share/foo/extra.conf")

    (conf_d / "40-dirlink.conf").symlink_to("/etc/foo.d/subdir.conf")
    (conf_d / "50-broken.conf").symlink_to("/etc/does-not-exist.conf")
    (conf_d / "60-masked.conf").symlink_to("/dev/null")
    (conf_d / "70-loop-a.conf").symlink_to("/etc/foo.d/70-loop-b.conf")
    (conf_d / "70-loop-b.conf").symlink_to("/etc/foo.d/70-loop-a.conf")

    dev_null = tmp_path / "dev/null"
    dev_null.parent.mkdir(parents=True)
    dev_null.write_text("")

    ctx = SystemContext(tmp_path)
    assert ctx.list_files("/etc/foo.d") == [
        "/etc/foo.d/10-a.conf",
        "/etc/foo.d/15-link.conf",
        "/etc/foo.d/20-b.conf",
        "/etc/foo.d/30-readme.txt",
    ]
    assert ctx.list_files("/etc/foo.d", suffix=".conf") == [
        "/etc/foo.d/10-a.conf",
        "/etc/foo.d/15-link.conf",
        "/etc/foo.d/20-b.conf",
    ]
    assert ctx.list_files("/etc/foo.d", full_paths=False) == [
        "10-a.conf",
        "15-link.conf",
        "20-b.conf",
        "30-readme.txt",
    ]
    assert ctx.list_files("/etc/foo.d", suffix=".conf", full_paths=False) == [
        "10-a.conf",
        "15-link.conf",
        "20-b.conf",
    ]


def test_list_files_missing_or_not_directory(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "regular.conf").write_text("x")

    ctx = SystemContext(tmp_path)
    assert ctx.list_files("/etc/missing.d") == []
    assert ctx.list_files("/etc/regular.conf") == []


def test_read_optional_file(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "present.conf").write_text("hello", encoding="utf-8")
    (etc / "subdir").mkdir()

    ctx = SystemContext(tmp_path)
    assert ctx.read_optional_file("/etc/present.conf") == "hello"
    assert ctx.read_optional_file("/etc/missing.conf") is None
    assert ctx.read_optional_file("/etc/subdir") is None


def test_systemctl_unit_activation(tmp_path):
    unit_dir = tmp_path / "usr/lib/systemd/system"
    wants_dir = tmp_path / "etc/systemd/system/sockets.target.wants"
    unit_dir.mkdir(parents=True)
    wants_dir.mkdir(parents=True)
    (unit_dir / "svc.service").write_text("[Unit]\n")
    (unit_dir / "svc.socket").write_text("[Unit]\n")
    (wants_dir / "svc.socket").symlink_to("/usr/lib/systemd/system/svc.socket")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.unit_activation("svc.service", "svc.socket") == (
        True,
        False,
        True,
    )
    assert ctx.systemctl.unit_activation("missing.service", "svc.socket") == (
        False,
        False,
        False,
    )


def test_has_separate_lib64_fedora_layout(tmp_path):
    (tmp_path / "usr/lib").mkdir(parents=True)
    (tmp_path / "usr/lib64").mkdir(parents=True)

    ctx = SystemContext(tmp_path)
    assert ctx.has_separate_lib64() is True


def test_has_separate_lib64_arch_symlink_layout(tmp_path):
    (tmp_path / "usr/lib").mkdir(parents=True)
    (tmp_path / "usr/lib64").symlink_to("lib")

    ctx = SystemContext(tmp_path)
    assert ctx.has_separate_lib64() is False


def test_has_separate_lib64_arch_absolute_symlink_layout(tmp_path):
    (tmp_path / "usr/lib").mkdir(parents=True)
    (tmp_path / "usr/lib64").symlink_to("/usr/lib")

    ctx = SystemContext(tmp_path)
    assert ctx.has_separate_lib64() is False


def test_has_separate_lib64_missing_or_non_dir(tmp_path):
    ctx = SystemContext(tmp_path)
    assert ctx.has_separate_lib64() is False

    (tmp_path / "usr/lib").mkdir(parents=True)
    assert ctx.has_separate_lib64() is False

    (tmp_path / "usr/lib64").write_text("not a dir")
    assert ctx.has_separate_lib64() is False

    (tmp_path / "usr/lib64").unlink()
    (tmp_path / "usr/lib64").symlink_to("/usr/nonexistent")
    assert ctx.has_separate_lib64() is False


def test_read_file_returns_none_on_missing_dir_and_bad_utf8(tmp_path):
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    bad_utf8 = tmp_path / "bad.txt"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x80")

    ctx = SystemContext(tmp_path)
    assert ctx.read_file("/missing.txt") is None
    assert ctx.read_file("/subdir") is None
    assert ctx.read_file("/bad.txt") is None
    assert ctx.read_file_bytes("/missing.bin") is None
    assert ctx.read_file_bytes("/subdir") is None


def test_read_file_handles_permission_denied_in_place(tmp_path, monkeypatch):
    target = tmp_path / "secret.txt"
    target.write_text("hidden")

    def deny_text(self, encoding="utf-8"):
        raise PermissionError("denied")

    def deny_bytes(self):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_text", deny_text)
    monkeypatch.setattr(Path, "read_bytes", deny_bytes)

    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=False, on_permission_denied=denied.append)
    assert ctx.read_file("/secret.txt") is None
    assert ctx.read_file_bytes("/secret.txt") is None
    assert denied == ["/secret.txt", "/secret.txt"]

    with pytest.raises(PermissionError):
        ctx.strict.read_file("/secret.txt")
    with pytest.raises(PermissionError):
        ctx.strict.read_file_bytes("/secret.txt")


@pytest.mark.parametrize(
    ("fail_indices", "expected_ok", "expected_calls"),
    [
        (set(), True, [["sudo", "-n", "true"]]),
        ({0}, True, [["sudo", "-n", "true"], ["sudo", "-v"], ["sudo", "-n", "true"]]),
        (
            {0, 2},
            False,
            [["sudo", "-n", "true"], ["sudo", "-v"], ["sudo", "-n", "true"]],
        ),
    ],
)
def test_verify_sudo_flows(monkeypatch, fail_indices, expected_ok, expected_calls):
    from nix_scribe.lib.target_fs import verify_sudo

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        idx = len(calls)
        calls.append(list(cmd))
        if idx in fail_indices:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert verify_sudo() is expected_ok
    assert calls == expected_calls


def test_cached_metadata_and_isolated_package_manager_detection(tmp_path):
    from nix_scribe.lib.packages.manager import PackageManager
    from nix_scribe.lib.packages.models import DiscoveredPackage

    class WorkingPM(PackageManager):
        name = "working"

        def detect(self, context: SystemContext) -> bool:
            return True

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return []

    class BrokenPM(PackageManager):
        name = "broken"

        def detect(self, context: SystemContext) -> bool:
            raise RuntimeError("boom")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return []

    ctx = SystemContext(tmp_path, package_managers=[WorkingPM, BrokenPM])
    assert "os_info" not in ctx.__dict__
    assert "package_managers" not in ctx.__dict__

    detected = ctx.package_managers
    assert [pm.name for pm in detected] == ["working"]
    assert "package_managers" in ctx.__dict__
    assert [pm.name for pm in ctx.__dict__["package_managers"]] == ["working"]


@pytest.mark.parametrize(
    ("returncode", "stderr", "expect_denied"),
    [
        (1, "", False),
        (1, "sudo: a password is required\n", True),
        (2, "", True),
    ],
)
def test_privileged_failure_distinguishes_sudo_error_from_missing_path(
    tmp_path, monkeypatch, returncode, stderr, expect_denied
):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=True, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(returncode, cmd, stderr=stderr)
        ),
    )
    assert ctx.path_exists("/target") is False
    assert denied == (["/target"] if expect_denied else [])


def test_verify_sudo_missing_binary_returns_false(monkeypatch):
    from nix_scribe.lib.target_fs import verify_sudo

    def raise_missing(cmd, **kwargs):
        raise FileNotFoundError("sudo")

    monkeypatch.setattr(subprocess, "run", raise_missing)
    assert verify_sudo() is False


def test_open_sqlite_falls_back_to_elevated_memory_copy(tmp_path, monkeypatch):
    import sqlite3

    db_file = tmp_path / "restricted.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE items (name TEXT)")
    conn.execute("INSERT INTO items VALUES ('ok')")
    conn.commit()
    conn.close()
    raw_bytes = db_file.read_bytes()

    real_connect = sqlite3.connect

    def deny_uri_open(database, *args, **kwargs):
        if isinstance(database, str) and database.startswith("file:"):
            raise sqlite3.OperationalError("unable to open database file")
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", deny_uri_open)

    ctx = SystemContext(tmp_path, use_sudo=True)
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        ctx,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=raw_bytes
        ),
    )

    with ctx.open_sqlite("/restricted.db") as ro_conn:
        rows = ro_conn.execute("SELECT name FROM items").fetchall()
    assert rows == [("ok",)]


def test_run_command_missing_sudo_raises_command_error(tmp_path, monkeypatch):
    from nix_scribe.lib.target_fs import _CommandError

    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=True, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: (_ for _ in ()).throw(FileNotFoundError("sudo")),
    )

    with pytest.raises(_CommandError, match="sudo binary not found"):
        ctx._run_command(["sudo", "-n", "true"])

    assert ctx.path_exists("/restricted") is False
    assert denied == ["/restricted"]


def test_open_sqlite_missing_file_does_not_warn_failed_read(tmp_path, caplog):
    import logging
    import sqlite3

    ctx = SystemContext(tmp_path)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(sqlite3.OperationalError):
            with ctx.open_sqlite("/does-not-exist.db"):
                pass
    assert "Failed to read" not in caplog.text


def test_elevated_missing_path_under_restricted_parent_does_not_record_denial(
    tmp_path, monkeypatch
):
    denied: list[str] = []
    ctx = SystemContext(tmp_path, use_sudo=True, on_permission_denied=denied.append)
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding="utf-8": (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        "os.readlink",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )

    def fake_run(cmd, **kwargs):
        # cat/ls/readlink fail with exit 1; follow-up `sudo -n test` exits 1 with empty stderr.
        raise subprocess.CalledProcessError(1, cmd, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert ctx.read_file("/root/missing.conf") is None
    assert ctx.list_directory("/root/missing.d") == []
    assert ctx.readlink("/root/not-a-link") is None
    assert denied == []


def test_lib_dirs():
    from nix_scribe.lib.context import lib_dirs

    assert lib_dirs("obs-plugins") == (
        "/usr/lib/obs-plugins",
        "/usr/lib64/obs-plugins",
        "/usr/lib/x86_64-linux-gnu/obs-plugins",
        "/usr/lib/aarch64-linux-gnu/obs-plugins",
    )
    assert lib_dirs("foo.so", include_32bit=True) == (
        "/usr/lib/foo.so",
        "/usr/lib64/foo.so",
        "/usr/lib/x86_64-linux-gnu/foo.so",
        "/usr/lib/aarch64-linux-gnu/foo.so",
        "/usr/lib32/foo.so",
        "/usr/lib/i386-linux-gnu/foo.so",
    )
    assert lib_dirs() == (
        "/usr/lib",
        "/usr/lib64",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/lib/aarch64-linux-gnu",
    )


def test_has_32bit_library(tmp_path):
    ctx = SystemContext(tmp_path)
    rel = "alsa-lib/libasound_module_pcm_pipewire.so"
    assert ctx.has_32bit_library(rel) is False

    # Arch symlink /usr/lib64 -> lib must not count as split 32-bit multilib.
    (tmp_path / "usr/lib/alsa-lib").mkdir(parents=True)
    (tmp_path / "usr/lib" / rel).write_text("64bit")
    (tmp_path / "usr/lib64").symlink_to("lib")
    assert ctx.has_32bit_library(rel) is False

    # Split Fedora layout counts only when both 64-bit and 32-bit files exist.
    (tmp_path / "usr/lib64").unlink()
    (tmp_path / "usr/lib64/alsa-lib").mkdir(parents=True)
    assert ctx.has_32bit_library(rel) is False
    (tmp_path / "usr/lib64" / rel).write_text("64bit")
    assert ctx.has_32bit_library(rel) is True

    # Ubuntu/Debian multiarch i386 path works even without split /usr/lib64.
    (tmp_path / "usr/lib64" / rel).unlink()
    (tmp_path / "usr/lib/i386-linux-gnu/alsa-lib").mkdir(parents=True)
    (tmp_path / "usr/lib/i386-linux-gnu" / rel).write_text("32bit")
    assert ctx.has_32bit_library(rel) is True

    # Arch multilib /usr/lib32 path also matches directly.
    (tmp_path / "usr/lib/i386-linux-gnu" / rel).unlink()
    (tmp_path / "usr/lib32/alsa-lib").mkdir(parents=True)
    (tmp_path / "usr/lib32" / rel).write_text("32bit")
    assert ctx.has_32bit_library(rel) is True


def test_glob(tmp_path: Path) -> None:
    conf_d = tmp_path / "etc" / "app" / "conf.d"
    sub_a = tmp_path / "etc" / "app" / "sites-a"
    sub_b = tmp_path / "etc" / "app" / "sites-b"
    for d in (conf_d, sub_a, sub_b):
        d.mkdir(parents=True)

    (conf_d / "20-b.conf").write_text("b")
    (conf_d / "10-a.conf").write_text("a")
    (conf_d / "README").write_text("skip")
    (conf_d / "dir.conf").mkdir()
    (sub_a / "site.conf").write_text("sa")
    (sub_b / "site.conf").write_text("sb")

    ctx = SystemContext(tmp_path)
    assert ctx.glob("/etc/app/conf.d/*.conf") == [
        "/etc/app/conf.d/10-a.conf",
        "/etc/app/conf.d/20-b.conf",
    ]
    assert ctx.glob("/etc/app/sites-*/*.conf") == [
        "/etc/app/sites-a/site.conf",
        "/etc/app/sites-b/site.conf",
    ]
    assert ctx.glob("/etc/app/conf.d/10-a.conf") == ["/etc/app/conf.d/10-a.conf"]
    assert ctx.glob("/etc/app/conf.d/missing.conf") == []


def test_lazy_sudo_single_shot_shared_across_context_and_strict(
    tmp_path: Path, monkeypatch
) -> None:
    secret_a = tmp_path / "secret_a"
    secret_b = tmp_path / "secret_b"
    secret_a.write_text("alpha")
    secret_b.write_text("beta")

    def deny_read_text(self, *args, **kwargs):
        if self in (secret_a, secret_b):
            raise PermissionError("denied")
        return original_read_text(self, *args, **kwargs)

    original_read_text = Path.read_text
    monkeypatch.setattr(Path, "read_text", deny_read_text)

    # Accepting elevation once on ctx.strict retries immediately and shares use_sudo with ctx.
    prompted: list[str] = []
    denied: list[str] = []
    ctx = SystemContext(
        tmp_path,
        on_sudo_needed=lambda p: prompted.append(p) or True,
        on_permission_denied=denied.append,
    )

    def fake_run(cmd, text=False):
        content = "alpha" if cmd[-1].endswith("secret_a") else "beta"
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=content)

    monkeypatch.setattr(ctx.strict, "_run_command", fake_run)
    monkeypatch.setattr(ctx, "_run_command", fake_run)

    assert ctx.strict.read_file("/secret_a") == "alpha"
    assert ctx.use_sudo is True
    assert ctx.strict.use_sudo is True
    assert ctx.read_file("/secret_b") == "beta"
    assert prompted == ["/secret_a"]
    assert denied == []

    # Declining elevation once on ctx prevents re-prompting on ctx.strict too.
    declined_prompts: list[str] = []
    declined_denials: list[str] = []
    ctx_no = SystemContext(
        tmp_path,
        on_sudo_needed=lambda p: (declined_prompts.append(p), False)[1],
        on_permission_denied=declined_denials.append,
    )

    assert ctx_no.read_file("/secret_a") is None
    assert ctx_no.use_sudo is False
    assert declined_prompts == ["/secret_a"]
    assert declined_denials == ["/secret_a"]

    with pytest.raises(PermissionError):
        ctx_no.strict.read_file("/secret_b")
    assert declined_prompts == ["/secret_a"]
