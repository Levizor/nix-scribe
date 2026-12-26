from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import RawExpr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.programs.gnupg.agent import gnupg_agent
from nix_scribe.tools.eval import NixEvalResult

MOCK_GPG_AGENT_CONF = """\
# /etc/gnupg/gpg-agent.conf
enable-ssh-support
allow-loopback-pinentry
default-cache-ttl 600
max-cache-ttl 7200
pinentry-program /usr/bin/pinentry-gnome3
log-file /var/log/gpg-agent.log
"""


def _make_user_unit(root: Path, unit: str, *, enable: bool = False) -> Path:
    unit_dir = root / "usr" / "lib" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / unit
    unit_file.write_text("[Unit]\nDescription=test\n", encoding="utf-8")
    if enable:
        wants_dir = root / "etc" / "systemd" / "user" / "sockets.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        link = wants_dir / unit
        link.symlink_to(f"/usr/lib/systemd/user/{unit}")
    return unit_file


def _make_binary(root: Path, name: str) -> Path:
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary = bin_dir / name
    binary.write_text("", encoding="utf-8")
    return binary


def test_gnupg_agent_empty(tmp_path: Path) -> None:
    assert gnupg_agent.scan(SystemContext(tmp_path)) is None


def test_gnupg_agent_masked_yields(tmp_path: Path) -> None:
    _make_binary(tmp_path, "gpg-agent")
    unit_dir = tmp_path / "etc" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "gpg-agent.socket").symlink_to("/dev/null")

    assert gnupg_agent.scan(SystemContext(tmp_path)) is None


def test_gnupg_agent_binary_only_no_sockets(tmp_path: Path) -> None:
    _make_binary(tmp_path, "gpg-agent")

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableBrowserSocket is False
    assert mod.enableExtraSocket is False
    assert mod.enableSSHSupport is False
    assert mod.pinentryPackage is None
    assert mod.settings == {}
    assert mod.resolve_claims() == {"gnupg"}


def test_gnupg_agent_full_config_and_sockets(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "gnupg"
    conf_dir.mkdir(parents=True)
    (conf_dir / "gpg-agent.conf").write_text(MOCK_GPG_AGENT_CONF, encoding="utf-8")
    _make_user_unit(tmp_path, "gpg-agent.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-browser.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-extra.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-ssh.socket", enable=False)

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableBrowserSocket is True
    assert mod.enableExtraSocket is True
    assert mod.enableSSHSupport is True
    assert isinstance(mod.pinentryPackage, RawExpr)
    assert mod.pinentryPackage.code == "pkgs.pinentry-gnome3"
    assert mod.settings == {
        "allow-loopback-pinentry": "",
        "default-cache-ttl": 600,
        "max-cache-ttl": 7200,
        "log-file": "/var/log/gpg-agent.log",
    }
    assert mod.resolve_claims() == {"gnupg", "pinentry-gnome3"}

    cfg = emit_config(mod, source="programs.gnupg.agent", prefix=mod.prefix)
    assert cfg.get(("programs", "gnupg", "agent", "enable")).value is True
    assert cfg.get(("programs", "gnupg", "agent", "enableBrowserSocket")).value is True
    assert cfg.get(("programs", "gnupg", "agent", "enableExtraSocket")).value is True
    assert cfg.get(("programs", "gnupg", "agent", "enableSSHSupport")).value is True
    assert (
        cfg.get(
            ("programs", "gnupg", "agent", "settings", "allow-loopback-pinentry")
        ).value
        == ""
    )
    assert (
        cfg.get(("programs", "gnupg", "agent", "settings", "default-cache-ttl")).value
        == 600
    )
    assert (
        cfg.get(("programs", "gnupg", "agent", "settings", "max-cache-ttl")).value
        == 7200
    )
    assert (
        cfg.get(("programs", "gnupg", "agent", "settings", "log-file")).value
        == "/var/log/gpg-agent.log"
    )


def test_gnupg_agent_ssh_socket_enables_ssh_support(tmp_path: Path) -> None:
    _make_user_unit(tmp_path, "gpg-agent.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-ssh.socket", enable=True)

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enableSSHSupport is True
    assert mod.enableBrowserSocket is False
    assert mod.enableExtraSocket is False


def test_gnupg_agent_pinentry_alternatives_symlink(tmp_path: Path) -> None:
    _make_binary(tmp_path, "gpg-agent")
    alt_dir = tmp_path / "etc" / "alternatives"
    alt_dir.mkdir(parents=True)
    (tmp_path / "usr" / "bin" / "pinentry-gtk-2").write_text("", encoding="utf-8")
    (alt_dir / "pinentry").symlink_to("/usr/bin/pinentry-gtk-2")
    (tmp_path / "usr" / "bin" / "pinentry").symlink_to("/etc/alternatives/pinentry")

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert isinstance(mod.pinentryPackage, RawExpr)
    assert mod.pinentryPackage.code == "pkgs.pinentry-gtk2"
    assert mod.resolve_claims() == {"gnupg", "pinentry-gtk2"}


def test_gnupg_agent_pinentry_fallback_binary(tmp_path: Path) -> None:
    _make_binary(tmp_path, "gpg-agent")
    _make_binary(tmp_path, "pinentry-curses")

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert isinstance(mod.pinentryPackage, RawExpr)
    assert mod.pinentryPackage.code == "pkgs.pinentry-curses"
    assert mod.resolve_claims() == {"gnupg", "pinentry-curses"}


@pytest.mark.nix_eval
def test_gnupg_agent_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    conf_dir = tmp_path / "etc" / "gnupg"
    conf_dir.mkdir(parents=True)
    (conf_dir / "gpg-agent.conf").write_text(MOCK_GPG_AGENT_CONF, encoding="utf-8")
    _make_user_unit(tmp_path, "gpg-agent.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-browser.socket", enable=True)
    _make_user_unit(tmp_path, "gpg-agent-extra.socket", enable=True)

    mod = gnupg_agent.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
