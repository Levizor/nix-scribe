from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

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


SYSTEMD_SSH_PROXY_CONFIG = """\
Host unix/* unix%* vsock/* vsock%* vsock-mux/* vsock-mux%* machine/* machine%*
    ProxyCommand /usr/lib/systemd/systemd-ssh-proxy %h %p
    ProxyUseFdpass yes
    CheckHostIP no
    StrictHostKeyChecking no
    UserKnownHostsFile /dev/null

Host .host
    ProxyCommand /usr/lib/systemd/systemd-ssh-proxy unix/run/ssh-unix-local/socket %p
    ProxyUseFdpass yes
    CheckHostIP no
    StrictHostKeyChecking no
    UserKnownHostsFile /dev/null
"""


def test_ssh_client_skips_systemd_ssh_proxy_dropin(tmp_path):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "20-systemd-ssh-proxy.conf").write_text(SYSTEMD_SSH_PROXY_CONFIG)

    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_skips_systemd_ssh_proxy_dropin_and_keeps_user_dropins(tmp_path):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "20-systemd-ssh-proxy.conf").write_text(SYSTEMD_SSH_PROXY_CONFIG)
    (conf_dir / "30-work.conf").write_text(
        "Host bastion\n    User ops\n    PasswordAuthentication no\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.extraConfig == "Host bastion\nUser ops\nPasswordAuthentication no"


def test_ssh_client_drops_entire_systemd_ssh_proxy_blocks_regardless_of_filename(
    tmp_path,
):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "99-proxy.conf").write_text(
        "Host unix/* vsock/*\n"
        "    ProxyCommand /usr/libexec/systemd/systemd-ssh-proxy %h %p\n"
        "    ProxyUseFdpass yes\n"
        "    CheckHostIP no\n"
        "    StrictHostKeyChecking no\n"
        "    UserKnownHostsFile /dev/null\n"
        "\n"
        "Host .host\n"
        "    ProxyCommand /lib/systemd/systemd-ssh-proxy unix/run/ssh-unix-local/socket %p\n"
        "    StrictHostKeyChecking no\n"
        "\n"
        "Host devbox\n"
        "    User alice\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.extraConfig == "Host devbox\nUser alice"


def test_ssh_client_skips_global_systemd_ssh_proxy_directive(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text(
        "ProxyCommand /usr/lib/systemd/systemd-ssh-proxy %h %p\nHashKnownHosts yes\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.extraConfig == "HashKnownHosts yes"


def test_ssh_client_ignores_non_conf_files_in_dropin_dir(tmp_path):
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "50-redhat.conf.rpmnew").write_text("SendEnv COLORTERM\n")
    (conf_dir / "README").write_text("HashKnownHosts yes\n")

    ctx = SystemContext(root=tmp_path)
    assert scan_ssh(ctx) is None


def test_ssh_client_keeps_host_specific_forward_x11_in_extra_config(tmp_path):
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text(
        "Host gui-box\n    ForwardX11 yes\n    User alice\n"
    )

    ctx = SystemContext(root=tmp_path)
    mod = scan_ssh(ctx)

    assert isinstance(mod, Ssh)
    assert mod.forwardX11 is None
    assert mod.extraConfig == "Host gui-box\nForwardX11 yes\nUser alice"


def test_ssh_client_skips_libvirt_ssh_proxy_dropin(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "30-libvirt-ssh-proxy.conf").write_text(
        "Host qemu/*\n    ProxyCommand /usr/libexec/libvirt-ssh-proxy %h %p\n"
    )

    assert scan_ssh(SystemContext(root=tmp_path)) is None


def test_ssh_client_preserves_forward_agent_in_extra_config(tmp_path: Path) -> None:
    ssh_dir = tmp_path / "etc" / "ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "ssh_config").write_text("ForwardAgent yes\n", encoding="utf-8")

    mod = scan_ssh(SystemContext(root=tmp_path))
    assert isinstance(mod, Ssh)
    assert mod.extraConfig == "ForwardAgent yes"


@pytest.mark.nix_eval
def test_ssh_client_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    conf_dir = tmp_path / "etc" / "ssh" / "ssh_config.d"
    conf_dir.mkdir(parents=True)
    (conf_dir / "20-systemd-ssh-proxy.conf").write_text(SYSTEMD_SSH_PROXY_CONFIG)
    (conf_dir / "30-work.conf").write_text(
        "Host bastion\n    User ops\n    PasswordAuthentication no\n"
    )
    (tmp_path / "etc" / "ssh" / "ssh_config").write_text(
        "Include /etc/ssh/ssh_config.d/*.conf\n"
        "Host *\n"
        "    ForwardX11 yes\n"
        "    AddKeysToAgent yes\n"
        "    GlobalKnownHostsFile /etc/ssh/ssh_known_hosts\n"
    )

    mod = scan_ssh(SystemContext(root=tmp_path))
    assert isinstance(mod, Ssh)
    assert mod.forwardX11 is True
    assert mod.startAgent is True
    assert mod.extraConfig == "Host bastion\nUser ops\nPasswordAuthentication no"
    assert assert_nix_evaluates(mod).ok
