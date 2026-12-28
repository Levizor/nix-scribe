from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.networking.firewall import PortClaim
from nix_scribe.scanners.services.openssh import scan as scan_openssh


def _enable_sshd_service(tmp_path):
    systemd_dir = tmp_path / "usr/lib/systemd/system"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / "sshd.service").touch()

    wants_dir = tmp_path / "etc/systemd/system/multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "sshd.service").symlink_to("/usr/lib/systemd/system/sshd.service")


def test_openssh_service_disabled(tmp_path):
    ctx = SystemContext(root=tmp_path)
    mod = scan_openssh(ctx)
    assert mod is None


def test_openssh_service_enabled_with_config(tmp_path):
    _enable_sshd_service(tmp_path)
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    sshd_config = ssh_dir / "sshd_config"
    sshd_config.write_text(
        "Port 2222\n"
        "PermitRootLogin prohibit-password\n"
        "PasswordAuthentication no\n"
        "HostKey /etc/ssh/ssh_host_ed25519_key\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_openssh(ctx)

    assert mod is not None
    assert mod.enable is True
    assert mod.ports == [2222]
    assert mod.settings["PermitRootLogin"] == "prohibit-password"
    assert mod.settings["PasswordAuthentication"] is False
    assert mod.hostKeys == [
        {"path": "/etc/ssh/ssh_host_ed25519_key", "type": "ed25519"}
    ]

    cfg = mod.to_config()
    assert cfg
    assert mod.resolve_claims() == {"openssh", PortClaim("tcp", 2222)}
    assert cfg.get(("services", "openssh", "enable")).value is True
    assert cfg.get(("services", "openssh", "ports")).value == [2222]
    assert cfg.get(("services", "openssh", "hostKeys")).value == [
        {"path": "/etc/ssh/ssh_host_ed25519_key", "type": "ed25519"}
    ]
    assert (
        cfg.get(("services", "openssh", "settings", "PermitRootLogin")).value
        == "prohibit-password"
    )
    assert (
        cfg.get(("services", "openssh", "settings", "PasswordAuthentication")).value
        is False
    )


def test_openssh_service_config_directory(tmp_path):
    _enable_sshd_service(tmp_path)
    ssh_dir = tmp_path / "etc" / "ssh"
    config_d = ssh_dir / "sshd_config.d"
    config_d.mkdir(parents=True)

    (ssh_dir / "sshd_config").write_text("Port 22\n")
    (config_d / "custom.conf").write_text("X11Forwarding yes\nBanner /etc/issue\n")

    ctx = SystemContext(root=tmp_path)
    mod = scan_openssh(ctx)

    assert mod is not None
    assert mod.enable is True
    assert mod.ports == [22]
    assert mod.settings["X11Forwarding"] is True
    assert mod.settings["Banner"] == "/etc/issue"
    assert mod.resolve_claims() == {"openssh", PortClaim("tcp", 22)}


def test_openssh_default_port_claims_tcp_22(tmp_path):
    _enable_sshd_service(tmp_path)
    mod = scan_openssh(SystemContext(root=tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"openssh", PortClaim("tcp", 22)}


def test_openssh_enabled_via_debian_ssh_service_and_alias(tmp_path):
    lib_dir = tmp_path / "lib/systemd/system"
    lib_dir.mkdir(parents=True)
    (lib_dir / "ssh.service").write_text("[Unit]\nDescription=OpenSSH\n")

    etc_dir = tmp_path / "etc/systemd/system"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sshd.service").symlink_to("/lib/systemd/system/ssh.service")

    ssh_dir = tmp_path / "etc/ssh/sshd_config.d"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "99-hardening.conf").write_text("PasswordAuthentication no\n")

    mod = scan_openssh(SystemContext(root=tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings["PasswordAuthentication"] is False


def test_openssh_permit_root_login_yes_no_emits_strings(tmp_path):
    _enable_sshd_service(tmp_path)
    ssh_dir = tmp_path / "etc/ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "sshd_config").write_text("PermitRootLogin no\n")

    mod = scan_openssh(SystemContext(root=tmp_path))
    assert mod is not None
    assert mod.settings["PermitRootLogin"] == "no"


def test_openssh_enabled_via_ssh_socket(tmp_path):
    lib_dir = tmp_path / "usr/lib/systemd/system"
    lib_dir.mkdir(parents=True)
    (lib_dir / "ssh.socket").write_text("[Unit]\nDescription=OpenSSH socket\n")

    wants_dir = tmp_path / "etc/systemd/system/sockets.target.wants"
    wants_dir.mkdir(parents=True)
    (wants_dir / "ssh.socket").symlink_to("/usr/lib/systemd/system/ssh.socket")

    mod = scan_openssh(SystemContext(root=tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_openssh_access_control_lists(tmp_path):
    _enable_sshd_service(tmp_path)
    config_d = tmp_path / "etc/ssh/sshd_config.d"
    config_d.mkdir(parents=True)
    (config_d / "10-base.conf").write_text(
        "AllowUsers johnny deploy\nAllowGroups wheel\n"
    )
    (config_d / "20-extra.conf").write_text(
        "AllowUsers deploy alice\nDenyUsers bob\nDenyGroups locked\n"
    )

    mod = scan_openssh(SystemContext(root=tmp_path))
    assert mod is not None
    assert mod.settings["AllowUsers"] == ["johnny", "deploy", "alice"]
    assert mod.settings["AllowGroups"] == ["wheel"]
    assert mod.settings["DenyUsers"] == ["bob"]
    assert mod.settings["DenyGroups"] == ["locked"]
