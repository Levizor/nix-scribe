from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.programs.ssh import Ssh
from nix_scribe.scanners.programs.ssh import scan as scan_ssh


def test_ssh_client_disabled(tmp_path):
    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_enabled_with_config(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    ssh_config = ssh_dir / "ssh_config"
    ssh_config.write_text("ForwardX11 yes\nAddKeysToAgent yes\nHashKnownHosts yes\n")

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.forwardX11 is True
    assert mod.startAgent is True
    assert "HashKnownHosts yes" in mod.extraConfig
    assert mod.resolve_claims() == {"openssh"}

    cfg = mod.to_config(source="programs.ssh")
    assert cfg.get(("programs", "ssh", "forwardX11")).value is True
    assert cfg.get(("programs", "ssh", "startAgent")).value is True
    assert cfg.get(("programs", "ssh", "extraConfig")).value == "HashKnownHosts yes"


def test_ssh_client_enabled_with_config_dir(tmp_path):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "10-agent.conf").write_text("AddKeysToAgent yes\n")

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.startAgent is True
    assert mod.resolve_claims() == {"openssh"}

    cfg = mod.to_config(source="programs.ssh")
    assert cfg.get(("programs", "ssh", "startAgent")).value is True


def test_ssh_client_binary_only_returns_none(tmp_path):
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    ssh_bin = bin_dir / "ssh"
    ssh_bin.touch(mode=0o755)

    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_stock_defaults_return_none(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text(
        "Include /etc/ssh/ssh_config.d/*.conf\n"
        "Include /nix/store/abc-ssh/ssh_config\n"
        "Host *\n"
        "    ForwardX11 no\n"
        "    GlobalKnownHostsFile /etc/ssh/ssh_known_hosts\n"
    )

    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_filters_includes_and_defaults_keeps_custom(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text(
        "Include /etc/ssh/ssh_config.d/*.conf\n"
        "Host *\n"
        "    ForwardX11 no\n"
        "    GlobalKnownHostsFile /etc/ssh/ssh_known_hosts\n"
        "    SendEnv LANG LC_*\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.forwardX11 is None
    assert mod.extraConfig == "Host *\nSendEnv LANG LC_*"

    cfg = mod.to_config(source="programs.ssh")
    assert cfg.get(("programs", "ssh", "forwardX11")) is None
    assert (
        cfg.get(("programs", "ssh", "extraConfig")).value == "Host *\nSendEnv LANG LC_*"
    )


def test_ssh_client_skips_systemd_ssh_proxy_dropin(tmp_path):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "20-systemd-ssh-proxy.conf").write_text(
        "Host unix/* unix%* vsock/* vsock%* vsock-mux/* vsock-mux%* machine/* machine%*\n"
        "    ProxyCommand /usr/lib/systemd/systemd-ssh-proxy %h %p\n"
    )

    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_skips_systemd_ssh_proxy_directive(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text(
        "ProxyCommand /usr/lib/systemd/systemd-ssh-proxy %h %p\nHashKnownHosts yes\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.extraConfig == "HashKnownHosts yes"
