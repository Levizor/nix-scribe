from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.modules.nixos.security.polkit import Polkit
from nix_scribe.scanners.security.polkit import polkit

VENDOR_POLKIT_UNIT = """\
[Unit]
Description=Authorization Manager
Documentation=man:polkit(8)

[Service]
Type=dbus
BusName=org.freedesktop.PolicyKit1
ExecStart=/usr/lib/polkit-1/polkitd --no-debug
"""

DBUS_ACTIVATION_FILE = """\
[D-BUS Service]
Name=org.freedesktop.PolicyKit1
Exec=/usr/lib/polkit-1/polkitd --no-debug
User=root
SystemdService=polkit.service
"""

CUSTOM_ADMIN_RULE = """\
polkit.addAdminRule(function(action, subject) {
    return ["unix-group:sudo", "unix-user:alice"];
});
"""

DEFAULT_WHEEL_RULE = """\
polkit.addAdminRule(function(action, subject) {
    return ["unix-group:wheel"];
});
"""

CUSTOM_ACTION_RULE = """\
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.udisks2.filesystem-mount-system" &&
        subject.isInGroup("storage")) {
        return polkit.Result.YES;
    }
});
"""

POLKITD_CONF = """\
[Polkitd]
ExpirationSeconds=600
"""

DROPIN_OVERRIDE = """\
[Service]
ExecStart=
ExecStart=/usr/lib/polkit-1/polkitd --log-level=debug
"""


def _install_vendor_unit(root: Path) -> None:
    unit_dir = root / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "polkit.service").write_text(VENDOR_POLKIT_UNIT, encoding="utf-8")


def test_polkit_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert polkit.scan(context) is None


def test_polkit_scanner_empty_rules_dir_only(tmp_path: Path) -> None:
    (tmp_path / "etc/polkit-1/rules.d").mkdir(parents=True)
    context = SystemContext(tmp_path)
    assert polkit.scan(context) is None


def test_polkit_scanner_vendor_unit_only(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)

    mod = polkit.scan(SystemContext(tmp_path))

    assert isinstance(mod, Polkit)
    assert mod.enable is True
    assert mod.enablePkexecWrapper is None
    assert mod.adminIdentities == []
    assert mod.extraArgs == []
    assert mod.extraConfig is None
    assert mod.settings == {}
    assert mod.resolve_claims() == {"polkit"}


def test_polkit_scanner_masked_unit_returns_none(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    etc_systemd = tmp_path / "etc/systemd/system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "polkit.service").symlink_to("/dev/null")

    rules_dir = tmp_path / "etc/polkit-1/rules.d"
    rules_dir.mkdir(parents=True)
    (rules_dir / "49-custom.rules").write_text(CUSTOM_ACTION_RULE, encoding="utf-8")

    assert polkit.scan(SystemContext(tmp_path)) is None


def test_polkit_scanner_dbus_activation_only(tmp_path: Path) -> None:
    dbus_dir = tmp_path / "usr/share/dbus-1/system-services"
    dbus_dir.mkdir(parents=True)
    (dbus_dir / "org.freedesktop.PolicyKit1.service").write_text(
        DBUS_ACTIVATION_FILE, encoding="utf-8"
    )

    mod = polkit.scan(SystemContext(tmp_path))

    assert isinstance(mod, Polkit)
    assert mod.enable is True


def test_polkit_scanner_pkexec_setuid(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    pkexec = bin_dir / "pkexec"
    pkexec.write_text("", encoding="utf-8")
    pkexec.chmod(0o4755)

    mod = polkit.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enablePkexecWrapper is True


def test_polkit_scanner_pkexec_without_setuid(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    pkexec = bin_dir / "pkexec"
    pkexec.write_text("", encoding="utf-8")
    pkexec.chmod(0o755)

    mod = polkit.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enablePkexecWrapper is None


def test_polkit_scanner_rules_precedence_and_defaults(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    rules_dir = tmp_path / "etc/polkit-1/rules.d"
    rules_dir.mkdir(parents=True)
    (rules_dir / "10-admin.rules").write_text(CUSTOM_ADMIN_RULE, encoding="utf-8")
    (rules_dir / "50-default.rules").write_text(DEFAULT_WHEEL_RULE, encoding="utf-8")
    (rules_dir / "90-mount.rules").write_text(CUSTOM_ACTION_RULE, encoding="utf-8")
    (rules_dir / "README.txt").write_text("ignored", encoding="utf-8")

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.adminIdentities == ["unix-group:sudo", "unix-user:alice"]
    assert mod.extraConfig is not None
    assert "org.freedesktop.udisks2.filesystem-mount-system" in mod.extraConfig
    assert "ignored" not in mod.extraConfig


def test_polkit_scanner_default_wheel_admin_omitted(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    rules_dir = tmp_path / "etc/polkit-1/rules.d"
    rules_dir.mkdir(parents=True)
    (rules_dir / "50-default.rules").write_text(DEFAULT_WHEEL_RULE, encoding="utf-8")

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.adminIdentities == ["unix-group:wheel"]
    assert mod.extraConfig is None
    filtered, _ = filter_defaults(
        emit_config(mod, source="security.polkit", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("security", "polkit", "adminIdentities")) is None


def test_polkit_scanner_settings_and_dropin_extra_args(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    polkit_dir = tmp_path / "etc/polkit-1"
    polkit_dir.mkdir(parents=True)
    (polkit_dir / "polkitd.conf").write_text(POLKITD_CONF, encoding="utf-8")

    dropin_dir = tmp_path / "etc/systemd/system/polkit.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-debug.conf").write_text(DROPIN_OVERRIDE, encoding="utf-8")

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {"Polkitd": {"ExpirationSeconds": 600}}
    assert mod.extraArgs == ["--log-level=debug"]

    cfg = emit_config(mod, source="security.polkit", prefix=mod.prefix)
    assert cfg.get(("security", "polkit", "enable")).value is True
    assert (
        cfg.get(
            ("security", "polkit", "settings", "Polkitd", "ExpirationSeconds")
        ).value
        == 600
    )
    assert cfg.get(("security", "polkit", "extraArgs")).value == ["--log-level=debug"]


def test_polkit_scanner_invalid_expiration_ignored(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    polkit_dir = tmp_path / "etc/polkit-1"
    polkit_dir.mkdir(parents=True)
    (polkit_dir / "polkitd.conf").write_text(
        "[Polkitd]\nExpirationSeconds=0\n", encoding="utf-8"
    )

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {}


def test_polkit_scanner_default_expiration_omitted(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    polkit_dir = tmp_path / "etc/polkit-1"
    polkit_dir.mkdir(parents=True)
    (polkit_dir / "polkitd.conf").write_text(
        "[Polkitd]\nExpirationSeconds=300\n", encoding="utf-8"
    )

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {"Polkitd": {"ExpirationSeconds": 300}}
    filtered, _ = filter_defaults(
        emit_config(mod, source="security.polkit", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert (
        filtered.get(("security", "polkit", "settings", "Polkitd", "ExpirationSeconds"))
        is None
    )


def test_polkit_scanner_default_extra_args_omitted(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    dropin_dir = tmp_path / "etc/systemd/system/polkit.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-default.conf").write_text(
        "[Service]\nExecStart=\nExecStart=/usr/lib/polkit-1/polkitd --no-debug --log-level=notice\n",
        encoding="utf-8",
    )

    mod = polkit.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.extraArgs == ["--no-debug", "--log-level=notice"]
    filtered, _ = filter_defaults(
        emit_config(mod, source="security.polkit", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("security", "polkit", "extraArgs")) is None


def test_polkit_scanner_multiline_execstart_and_dropin_reset(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    etc_systemd = tmp_path / "etc/systemd/system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "polkit.service").write_text(
        "[Service]\nExecStart=/usr/lib/polkit-1/polkitd --old-flag\n",
        encoding="utf-8",
    )
    dropin_dir = etc_systemd / "polkit.service.d"
    dropin_dir.mkdir()
    (dropin_dir / "10-multiline.conf").write_text(
        "[Service]\nExecStart=\nExecStart=/usr/lib/polkit-1/polkitd \\\n"
        "--log-level=debug \\\n--no-debug\n",
        encoding="utf-8",
    )

    mod = polkit.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraArgs == ["--log-level=debug", "--no-debug"]

    (dropin_dir / "20-clear.conf").write_text(
        "[Service]\nExecStart=\n", encoding="utf-8"
    )
    cleared = polkit.scan(SystemContext(tmp_path))
    assert cleared is not None
    assert cleared.extraArgs == []


@pytest.mark.nix_eval
def test_polkit_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_vendor_unit(tmp_path)

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    pkexec = bin_dir / "pkexec"
    pkexec.write_text("", encoding="utf-8")
    pkexec.chmod(0o4755)

    rules_dir = tmp_path / "etc/polkit-1/rules.d"
    rules_dir.mkdir(parents=True)
    (rules_dir / "10-admin.rules").write_text(CUSTOM_ADMIN_RULE, encoding="utf-8")
    (rules_dir / "49-mount.rules").write_text(CUSTOM_ACTION_RULE, encoding="utf-8")

    (tmp_path / "etc/polkit-1/polkitd.conf").write_text(POLKITD_CONF, encoding="utf-8")

    dropin_dir = tmp_path / "etc/systemd/system/polkit.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-debug.conf").write_text(DROPIN_OVERRIDE, encoding="utf-8")

    mod = polkit.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


def test_polkit_skips_fedora_pkla_compat_rules(tmp_path: Path) -> None:
    _install_vendor_unit(tmp_path)
    rules_dir = tmp_path / "etc/polkit-1/rules.d"
    rules_dir.mkdir(parents=True)
    (rules_dir / "49-polkit-pkla-compat.rules").write_text(
        "polkit.addRule(function(action, subject) { return null; });\n",
        encoding="utf-8",
    )

    mod = polkit.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraConfig is None
