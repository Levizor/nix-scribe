from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.security.sudo import Sudo
from nix_scribe.scanners.security.sudo import sudo

SUDOERS_CONTENT = """
Defaults env_reset
Defaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults env_keep += "TERMINFO TERMINFO_DIRS"
root ALL=(ALL:ALL) ALL
alice ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx
"""

WHEEL_NOPASSWD_CONTENT = "%wheel ALL=(ALL:ALL) NOPASSWD: ALL\n"


def test_sudo_scanner_empty(tmp_path):
    context = SystemContext(tmp_path)
    assert sudo.scan(context) is None


def test_sudo_scanner_filesystem(tmp_path):
    assert sudo.scan
    etc_path = tmp_path / "etc"
    etc_path.mkdir()
    (etc_path / "sudoers").write_text(SUDOERS_CONTENT)

    sudoers_d = etc_path / "sudoers.d"
    sudoers_d.mkdir()
    (sudoers_d / "10-wheel").write_text(WHEEL_NOPASSWD_CONTENT)

    usr_bin = tmp_path / "usr/bin"
    usr_bin.mkdir(parents=True)
    sudo_bin = usr_bin / "sudo"
    sudo_bin.touch()
    sudo_bin.chmod(0o4755)

    context = SystemContext(tmp_path)
    mod = sudo.scan(context)

    assert isinstance(mod, Sudo)
    assert mod.enable is True
    assert mod.wheelNeedsPassword is False
    assert mod.keepTerminfo is True
    assert not mod.execWheelOnly
    assert "alice ALL=(ALL) NOPASSWD" in mod.extraConfig
    assert mod.resolve_claims() == {"sudo"}

    cfg = mod.to_config()
    assert cfg.get(("security", "sudo", "enable")).value is True
    assert cfg.get(("security", "sudo", "wheelNeedsPassword")).value is False
    assert cfg.get(("security", "sudo", "keepTerminfo")).value is True
    assert ("security", "sudo", "execWheelOnly") not in cfg
    extra = cfg.get(("security", "sudo", "extraConfig")).value
    assert "TERMINFO" not in extra
    assert "alice ALL=(ALL) NOPASSWD" in extra


def test_sudo_scanner_exec_wheel_only(tmp_path):
    etc_path = tmp_path / "etc"
    etc_path.mkdir()
    (etc_path / "sudoers").write_text("root ALL=(ALL:ALL) ALL\n")

    usr_bin = tmp_path / "usr/bin"
    usr_bin.mkdir(parents=True)
    sudo_bin = usr_bin / "sudo"
    sudo_bin.touch()
    sudo_bin.chmod(0o4750)

    context = SystemContext(tmp_path)
    mod = sudo.scan(context)

    assert isinstance(mod, Sudo)
    assert mod.execWheelOnly is True
    assert mod.wheelNeedsPassword is None
    assert mod.keepTerminfo is False

    cfg = mod.to_config()
    assert ("security", "sudo", "wheelNeedsPassword") not in cfg
    assert cfg.get(("security", "sudo", "keepTerminfo")).value is False


def test_sudo_scanner_wheel_nopasswd_tag_combinations(tmp_path):
    etc_path = tmp_path / "etc"
    etc_path.mkdir()

    for rule in (
        "%wheel  ALL=(ALL:ALL)    NOPASSWD:SETENV: ALL\n",
        "%wheel ALL=(ALL:ALL) SETENV:NOPASSWD: ALL\n",
        "%wheel ALL=(ALL:ALL) NOPASSWD: SETENV: ALL\n",
    ):
        (etc_path / "sudoers").write_text(f"root ALL=(ALL:ALL) ALL\n{rule}")
        mod = sudo.scan(SystemContext(tmp_path))
        assert isinstance(mod, Sudo)
        assert mod.wheelNeedsPassword is False
        assert mod.extraConfig is None
        cfg = mod.to_config()
        assert cfg.get(("security", "sudo", "wheelNeedsPassword")).value is False
        assert ("security", "sudo", "extraConfig") not in cfg


def test_sudo_scanner_wheel_specific_command_not_treated_as_all(tmp_path):
    etc_path = tmp_path / "etc"
    etc_path.mkdir()
    (etc_path / "sudoers").write_text(
        "root ALL=(ALL:ALL) ALL\n"
        "%wheel ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx\n"
    )

    mod = sudo.scan(SystemContext(tmp_path))
    assert isinstance(mod, Sudo)
    assert mod.wheelNeedsPassword is None
    assert (
        mod.extraConfig == "%wheel ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx"
    )


def test_sudo_scanner_filters_arch_boilerplate(tmp_path):
    etc_path = tmp_path / "etc"
    etc_path.mkdir()
    (etc_path / "sudoers").write_text(
        'Defaults!/usr/bin/visudo env_keep += "SUDO_EDITOR EDITOR VISUAL"\n'
        "@includedir /etc/sudoers.d\n"
        "%wheel ALL=(ALL) ALL\n"
    )

    sudoers_d = etc_path / "sudoers.d"
    sudoers_d.mkdir()
    (sudoers_d / "10-wheel").write_text("%wheel ALL=(ALL:ALL) NOPASSWD: ALL\n")

    mod = sudo.scan(SystemContext(tmp_path))
    assert isinstance(mod, Sudo)
    assert mod.enable is True
    assert mod.wheelNeedsPassword is False
    assert mod.keepTerminfo is False
    assert mod.extraConfig is None


def test_sudo_scanner_filters_wheel_all_without_nopasswd(tmp_path):
    etc_path = tmp_path / "etc"
    etc_path.mkdir()
    (etc_path / "sudoers").write_text(
        "root ALL=(ALL:ALL) ALL\n"
        "%wheel ALL=(ALL) ALL\n"
        "%wheel ALL=(postgres) ALL\n"
        "Defaults!/usr/bin/nvim env_keep += EDITOR\n"
    )

    mod = sudo.scan(SystemContext(tmp_path))
    assert isinstance(mod, Sudo)
    assert mod.wheelNeedsPassword is None
    assert mod.extraConfig == (
        "%wheel ALL=(postgres) ALL\nDefaults!/usr/bin/nvim env_keep += EDITOR"
    )
