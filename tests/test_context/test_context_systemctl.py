from __future__ import annotations

from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext

GENERIC_SYSTEM_ROOT = Path(__file__).parent.parent / "systems/generic"


@pytest.fixture
def system_context():
    return SystemContext(GENERIC_SYSTEM_ROOT)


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


def test_systemctl_elevation_request_without_sudo(monkeypatch, tmp_path):
    from nix_scribe.lib.context import ElevationRequest
    from nix_scribe.lib.systemctl import Systemctl

    ctx = SystemContext(tmp_path, use_sudo=False)
    monkeypatch.setattr(
        "os.listdir",
        lambda path: (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(ctx, "path_exists", lambda path: True)

    with pytest.raises(ElevationRequest):
        Systemctl(ctx)


def test_systemctl_elevation_request_on_readlink(monkeypatch, tmp_path):
    from nix_scribe.lib.context import ElevationRequest
    from nix_scribe.lib.systemctl import Systemctl

    ctx = SystemContext(tmp_path, use_sudo=False)
    monkeypatch.setattr(ctx, "path_exists", lambda path: True)
    monkeypatch.setattr(ctx, "list_directory", lambda path: ["foo.service"])
    monkeypatch.setattr(ctx, "is_symlink", lambda path: True)

    def raise_elevation(path, recursive=False):
        raise ElevationRequest(path, "Permission denied")

    monkeypatch.setattr(ctx, "readlink", raise_elevation)

    with pytest.raises(ElevationRequest):
        Systemctl(ctx)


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
