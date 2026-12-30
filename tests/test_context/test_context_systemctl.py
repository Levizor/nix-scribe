from __future__ import annotations

from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext


@pytest.fixture
def system_context(tmp_path: Path):
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    etc_dir = tmp_path / "etc" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    etc_dir.mkdir(parents=True)

    for unit in ("sddm.service", "gdm.service", "getty@.service", "nginx.service"):
        (unit_dir / unit).write_text("[Unit]\n", encoding="utf-8")

    (etc_dir / "display-manager.service").symlink_to(
        "/usr/lib/systemd/system/sddm.service"
    )
    (etc_dir / "bluetooth.service").symlink_to("/dev/null")

    multi_user = etc_dir / "multi-user.target.wants"
    multi_user.mkdir()
    (multi_user / "nginx.service").symlink_to("/usr/lib/systemd/system/nginx.service")

    getty_wants = etc_dir / "getty.target.wants"
    getty_wants.mkdir()
    (getty_wants / "getty@tty1.service").symlink_to(
        "/usr/lib/systemd/system/getty@.service"
    )
    return SystemContext(tmp_path)


def test_systemctl_is_enabled_via_alias(system_context):
    """Test service enabled via a base-directory symlink alias."""
    assert system_context.systemctl.is_enabled("sddm") is True
    assert system_context.systemctl.is_enabled("sddm.service") is True


def test_systemctl_is_enabled_via_wants(system_context):
    """Test service enabled via a target .wants directory."""
    assert system_context.systemctl.is_enabled("nginx") is True


def test_systemctl_template_service(system_context):
    """Test an instantiated template service."""
    assert system_context.systemctl.exists("getty@tty1") is True
    assert system_context.systemctl.is_enabled("getty@tty1.service") is True


def test_systemctl_masked_service(system_context):
    """Test that a masked service is treated as non-existent and disabled."""
    assert system_context.systemctl.exists("bluetooth") is False
    assert system_context.systemctl.is_enabled("bluetooth") is False


def test_systemctl_is_disabled(system_context):
    """Test a service that exists on disk but has no enablement symlinks."""
    assert system_context.systemctl.exists("gdm") is True
    assert system_context.systemctl.is_enabled("gdm") is False
    assert system_context.systemctl.is_disabled("gdm") is True


def test_systemctl_nonexistent(system_context):
    """Test a service that does not exist anywhere."""
    assert system_context.systemctl.exists("nonexistent-service") is False
    assert system_context.systemctl.is_enabled("nonexistent-service") is False
    assert system_context.systemctl.is_disabled("nonexistent-service") is False


def test_systemctl_elevation_fallback(monkeypatch, tmp_path):
    import subprocess

    from nix_scribe.lib.systemctl import Systemctl

    ctx = SystemContext(tmp_path, use_sudo=True)

    def mock_run(cmd, text=False):
        cmd_str = " ".join(cmd)
        if "test -e" in cmd_str:
            return subprocess.CompletedProcess(args=cmd, returncode=0)
        if "ls -1A" in cmd_str and "etc/systemd/system" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout="nginx.service\nmulti-user.target.wants\n",
            )
        if "ls -1A" in cmd_str and "multi-user.target.wants" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="nginx.service\n"
            )
        if "test -h" in cmd_str:
            return subprocess.CompletedProcess(args=cmd, returncode=0)
        if "readlink" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout="/usr/lib/systemd/system/nginx.service\n",
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="")

    monkeypatch.setattr(ctx, "_run_command", mock_run)
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        "os.readlink",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(ctx, "path_exists", lambda path: True)

    ctl = Systemctl(ctx)
    assert ctl.exists("nginx") is True
    assert ctl.is_enabled("nginx") is True


def test_systemctl_permission_denied_records_denial(monkeypatch, tmp_path):
    from nix_scribe.lib.systemctl import Systemctl

    ctx = SystemContext(tmp_path, use_sudo=False)
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(ctx, "path_exists", lambda path: True)

    with ctx.capture_permission_denials() as denied:
        ctl = Systemctl(ctx)

    assert denied
    assert ctl.exists("nginx") is False


def test_systemctl_in_place_elevation_on_readlink(monkeypatch, tmp_path):
    import subprocess

    from nix_scribe.lib.systemctl import Systemctl

    prompts: list[str] = []
    ctx = SystemContext(
        tmp_path,
        use_sudo=False,
        request_elevation=lambda p: (prompts.append(p) or True),
    )
    usr_units = tmp_path / "usr/lib/systemd/system"
    usr_units.mkdir(parents=True)
    (usr_units / "foo.service").write_text("[Unit]\n", encoding="utf-8")
    etc_units = tmp_path / "etc/systemd/system/multi-user.target.wants"
    etc_units.mkdir(parents=True)
    link = etc_units / "foo.service"
    link.symlink_to("/usr/lib/systemd/system/foo.service")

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

    ctl = Systemctl(ctx)
    assert prompts == ["/etc/systemd/system/multi-user.target.wants/foo.service"]
    assert ctl.is_enabled("foo.service") is True


def test_systemctl_socket_units(tmp_path):
    usr_units = tmp_path / "usr/lib/systemd/system"
    etc_units = tmp_path / "etc/systemd/system"
    sockets_wants = etc_units / "sockets.target.wants"
    usr_units.mkdir(parents=True)
    sockets_wants.mkdir(parents=True)

    (usr_units / "docker.socket").write_text("[Unit]\n")
    (sockets_wants / "docker.socket").symlink_to(
        "/usr/lib/systemd/system/docker.socket"
    )

    (usr_units / "cups.socket").write_text("[Unit]\n")
    (etc_units / "cups-alias.socket").symlink_to("/usr/lib/systemd/system/cups.socket")

    (usr_units / "avahi-daemon.socket").write_text("[Unit]\n")
    (etc_units / "avahi-daemon.socket").symlink_to("/dev/null")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.exists("docker.socket") is True
    assert ctx.systemctl.is_enabled("docker.socket") is True
    assert ctx.systemctl.is_masked("docker.socket") is False

    assert ctx.systemctl.exists("cups.socket") is True
    assert ctx.systemctl.is_enabled("cups.socket") is True
    assert ctx.systemctl.is_masked("cups.socket") is False

    assert ctx.systemctl.exists("avahi-daemon.socket") is False
    assert ctx.systemctl.is_enabled("avahi-daemon.socket") is False
    assert ctx.systemctl.is_masked("avahi-daemon.socket") is True


def test_systemctl_timer_units(tmp_path):
    usr_units = tmp_path / "usr/lib/systemd/system"
    timers_wants = tmp_path / "etc/systemd/system/timers.target.wants"
    usr_units.mkdir(parents=True)
    timers_wants.mkdir(parents=True)

    (usr_units / "fstrim.timer").write_text("[Unit]\n")
    (timers_wants / "fstrim.timer").symlink_to("/usr/lib/systemd/system/fstrim.timer")

    (usr_units / "snapper-timeline@.timer").write_text("[Unit]\n")
    (timers_wants / "snapper-timeline@root.timer").symlink_to(
        "/usr/lib/systemd/system/snapper-timeline@.timer"
    )

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.exists("fstrim.timer") is True
    assert ctx.systemctl.is_enabled("fstrim.timer") is True
    assert ctx.systemctl.is_disabled("fstrim.timer") is False

    assert ctx.systemctl.exists("snapper-timeline@root.timer") is True
    assert ctx.systemctl.is_enabled("snapper-timeline@root.timer") is True
    assert ctx.systemctl.exists("snapper-timeline@home.timer") is True
    assert ctx.systemctl.is_enabled("snapper-timeline@home.timer") is False
    assert ctx.systemctl.is_disabled("snapper-timeline@home.timer") is True


def test_systemctl_mount_units(tmp_path):
    usr_units = tmp_path / "usr/lib/systemd/system"
    local_fs_wants = tmp_path / "etc/systemd/system/local-fs.target.wants"
    usr_units.mkdir(parents=True)
    local_fs_wants.mkdir(parents=True)

    (usr_units / "tmp.mount").write_text("[Unit]\n")
    (local_fs_wants / "tmp.mount").symlink_to("/usr/lib/systemd/system/tmp.mount")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.exists("tmp.mount") is True
    assert ctx.systemctl.is_enabled("tmp.mount") is True
    assert ctx.systemctl.is_masked("tmp.mount") is False

    (tmp_path / "etc/systemd/system/tmp.mount").symlink_to("/dev/null")
    masked_ctx = SystemContext(tmp_path)
    assert masked_ctx.systemctl.exists("tmp.mount") is False
    assert masked_ctx.systemctl.is_enabled("tmp.mount") is False
    assert masked_ctx.systemctl.is_masked("tmp.mount") is True


def test_systemctl_bare_service_compat_and_is_masked(tmp_path):
    usr_units = tmp_path / "usr/lib/systemd/system"
    etc_units = tmp_path / "etc/systemd/system"
    multi_user_wants = etc_units / "multi-user.target.wants"
    usr_units.mkdir(parents=True)
    multi_user_wants.mkdir(parents=True)

    (usr_units / "sshd.service").write_text("[Unit]\n")
    (multi_user_wants / "sshd.service").symlink_to(
        "/usr/lib/systemd/system/sshd.service"
    )

    (usr_units / "bluetooth.service").write_text("[Unit]\n")
    (etc_units / "bluetooth.service").symlink_to("/dev/null")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.exists("sshd") is True
    assert ctx.systemctl.is_enabled("sshd") is True
    assert ctx.systemctl.is_enabled("sshd.service") is True
    assert ctx.systemctl.is_masked("sshd") is False
    assert ctx.systemctl.is_masked("sshd.service") is False

    assert ctx.systemctl.is_masked("bluetooth") is True
    assert ctx.systemctl.is_masked("bluetooth.service") is True
    assert ctx.systemctl.exists("bluetooth") is False
    assert ctx.systemctl.is_enabled("bluetooth") is False


def test_user_systemctl_units_aliases_and_masks(tmp_path):
    usr_user = tmp_path / "usr/lib/systemd/user"
    etc_user = tmp_path / "etc/systemd/user"
    sockets_wants = etc_user / "sockets.target.wants"
    pipewire_wants = etc_user / "pipewire.service.wants"
    usr_user.mkdir(parents=True)
    sockets_wants.mkdir(parents=True)
    pipewire_wants.mkdir(parents=True)

    (usr_user / "pipewire.service").write_text("[Unit]\n")
    (usr_user / "pipewire.socket").write_text("[Socket]\n")
    (sockets_wants / "pipewire.socket").symlink_to(
        "/usr/lib/systemd/user/pipewire.socket"
    )

    (usr_user / "wireplumber.service").write_text("[Unit]\n")
    (pipewire_wants / "pipewire-session-manager.service").symlink_to(
        "/usr/lib/systemd/user/wireplumber.service"
    )

    (usr_user / "pulseaudio.socket").write_text("[Socket]\n")
    (etc_user / "pulseaudio.socket").symlink_to("/dev/null")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.exists("pipewire.service") is False
    assert ctx.user_systemctl.exists("pipewire.service") is True
    assert ctx.user_systemctl.is_enabled("pipewire.socket") is True
    assert ctx.user_systemctl.is_enabled("wireplumber.service") is True
    assert ctx.user_systemctl.is_masked("pulseaudio.socket") is True
    assert ctx.user_systemctl.is_enabled("pulseaudio.socket") is False


def test_systemctl_enabled_instances(tmp_path):
    usr_sys = tmp_path / "usr/lib/systemd/system"
    etc_sys = tmp_path / "etc/systemd/system"
    wants = etc_sys / "getty.target.wants"
    usr_sys.mkdir(parents=True)
    wants.mkdir(parents=True)

    (usr_sys / "ly@.service").write_text("[Unit]\n")
    (wants / "ly@tty2.service").symlink_to("/usr/lib/systemd/system/ly@.service")
    (wants / "ly@tty1.service").symlink_to("/usr/lib/systemd/system/ly@.service")
    (wants / "ly@tty3.service").symlink_to("/usr/lib/systemd/system/ly@.service")
    (etc_sys / "ly@tty3.service").symlink_to("/dev/null")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.enabled_instances("ly@.service") == [
        "ly@tty1.service",
        "ly@tty2.service",
    ]
    assert ctx.systemctl.enabled_instances("ly@") == [
        "ly@tty1.service",
        "ly@tty2.service",
    ]
    assert ctx.systemctl.enabled_instances("ly.service") == []


def test_systemctl_read_unit_precedence(tmp_path: Path) -> None:
    for rel, val in (
        ("lib/systemd/system", "from-lib"),
        ("usr/lib/systemd/system", "from-usr-lib"),
        ("run/systemd/system", "from-run"),
        ("etc/systemd/system", "from-etc"),
    ):
        d = tmp_path / rel
        d.mkdir(parents=True)
        (d / "demo.service").write_text(f"[Unit]\nDescription={val}\n")

    assert (
        SystemContext(tmp_path).systemctl.read_unit("demo").get("Unit", "Description")
        == "from-etc"
    )

    (tmp_path / "etc/systemd/system/demo.service").unlink()
    assert (
        SystemContext(tmp_path).systemctl.read_unit("demo").get("Unit", "Description")
        == "from-run"
    )

    (tmp_path / "run/systemd/system/demo.service").unlink()
    assert (
        SystemContext(tmp_path).systemctl.read_unit("demo").get("Unit", "Description")
        == "from-usr-lib"
    )

    (tmp_path / "usr/lib/systemd/system/demo.service").unlink()
    assert (
        SystemContext(tmp_path).systemctl.read_unit("demo").get("Unit", "Description")
        == "from-lib"
    )


def test_systemctl_read_unit_masking_and_override(tmp_path: Path) -> None:
    usr_dir = tmp_path / "usr/lib/systemd/system"
    run_dir = tmp_path / "run/systemd/system"
    etc_dir = tmp_path / "etc/systemd/system"
    etc_dropin = etc_dir / "demo.service.d"
    for d in (usr_dir, run_dir, etc_dropin):
        d.mkdir(parents=True)

    (usr_dir / "demo.service").write_text("[Unit]\nDescription=vendor\n")
    (etc_dropin / "10-extra.conf").write_text("[Service]\nRestart=always\n")
    (run_dir / "demo.service").symlink_to("/dev/null")

    assert SystemContext(tmp_path).systemctl.read_unit("demo.service") is None
    assert (
        SystemContext(tmp_path).systemctl.read_unit("demo.service", include_base=False)
        is None
    )

    # An /etc unit file overrides a /run mask.
    (etc_dir / "demo.service").write_text("[Unit]\nDescription=etc\n")
    unit = SystemContext(tmp_path).systemctl.read_unit("demo.service")
    assert unit is not None
    assert unit.get("Unit", "Description") == "etc"
    assert unit.get("Service", "Restart") == "always"

    # An /etc mask hides lower units and drop-ins.
    (etc_dir / "demo.service").unlink()
    (etc_dir / "demo.service").symlink_to("/dev/null")
    assert SystemContext(tmp_path).systemctl.read_unit("demo.service") is None


def test_systemctl_read_unit_dropin_shadowing_masking_and_reset(
    tmp_path: Path,
) -> None:
    usr_dir = tmp_path / "usr/lib/systemd/system"
    usr_d = usr_dir / "app.service.d"
    run_d = tmp_path / "run/systemd/system/app.service.d"
    etc_d = tmp_path / "etc/systemd/system/app.service.d"
    for d in (usr_d, run_d, etc_d):
        d.mkdir(parents=True)

    (usr_dir / "app.service").write_text(
        "[Service]\nExecStart=/usr/bin/app --base\nEnvironment=A=1\n"
    )
    (usr_d / "10-a.conf").write_text("[Service]\nEnvironment=B=vendor\n")
    (usr_d / "20-masked.conf").write_text("[Service]\nEnvironment=MASKED=1\n")
    (run_d / "10-a.conf").write_text("[Service]\nEnvironment=B=run\n")
    (etc_d / "20-masked.conf").symlink_to("/dev/null")
    (etc_d / "30-override.conf").write_text(
        "[Service]\nExecStart=\nExecStart=/usr/bin/app --override\n"
    )
    (etc_d / "99-ignored.txt").write_text("[Service]\nEnvironment=BAD=1\n")

    unit = SystemContext(tmp_path).systemctl.read_unit("app.service")
    assert unit is not None
    assert unit.get_all("Service", "ExecStart") == ["/usr/bin/app --override"]
    assert unit.get_all("Service", "Environment") == ["A=1", "B=run"]


def test_systemctl_read_unit_include_base_false_and_search_paths(
    tmp_path: Path,
) -> None:
    usr_dir = tmp_path / "usr/lib/systemd/system"
    etc_d = tmp_path / "etc/systemd/system/svc.service.d"
    usr_dir.mkdir(parents=True)
    etc_d.mkdir(parents=True)

    (usr_dir / "svc.service").write_text("[Service]\nExecStart=/usr/bin/stock\n")
    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.read_unit("svc.service", include_base=False) is None
    assert (
        ctx.systemctl.read_unit(
            "svc.service",
            search_paths=["/etc/systemd/system", "/run/systemd/system"],
        )
        is None
    )

    (etc_d / "10-custom.conf").write_text("[Service]\nRestart=no\n")
    dropins = ctx.systemctl.read_unit("svc.service", include_base=False)
    assert dropins is not None
    assert dropins.get("Service", "ExecStart") is None
    assert dropins.get("Service", "Restart") == "no"


def test_systemctl_read_unit_template_inheritance(tmp_path: Path) -> None:
    usr_dir = tmp_path / "usr/lib/systemd/system"
    tmpl_d = usr_dir / "worker@.service.d"
    inst_d = tmp_path / "etc/systemd/system/worker@alpha.service.d"
    for d in (tmpl_d, inst_d):
        d.mkdir(parents=True)

    (usr_dir / "worker@.service").write_text(
        "[Service]\nExecStart=/usr/bin/worker %i\n"
    )
    (tmpl_d / "10-tmpl.conf").write_text("[Service]\nEnvironment=SCOPE=template\n")
    (inst_d / "20-inst.conf").write_text("[Service]\nEnvironment=SCOPE=instance\n")

    unit = SystemContext(tmp_path).systemctl.read_unit("worker@alpha.service")
    assert unit is not None
    assert unit.get("Service", "ExecStart") == "/usr/bin/worker %i"
    assert unit.get_all("Service", "Environment") == [
        "SCOPE=template",
        "SCOPE=instance",
    ]


def test_user_systemctl_read_unit_and_non_utf8_skipped(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user_dir = tmp_path / "usr/lib/systemd/user"
    user_d = tmp_path / "etc/systemd/user/agent.service.d"
    user_dir.mkdir(parents=True)
    user_d.mkdir(parents=True)

    (user_dir / "agent.service").write_text("[Unit]\nDescription=user agent\n")
    (user_d / "10-bad.conf").write_bytes(b"\xff\xfe\x00\x80")
    (user_d / "20-good.conf").write_text("[Service]\nRestart=on-failure\n")

    ctx = SystemContext(tmp_path)
    assert ctx.systemctl.read_unit("agent.service") is None
    assert ctx.systemctl.read_unit("missing.service") is None

    import logging

    with caplog.at_level(logging.WARNING):
        unit = ctx.user_systemctl.read_unit("agent")
    assert unit is not None
    assert unit.get("Unit", "Description") == "user agent"
    assert unit.get("Service", "Restart") == "on-failure"
    assert "Failed to read /etc/systemd/user/agent.service.d/10-bad.conf" in (
        caplog.text
    )
