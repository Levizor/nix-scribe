from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.virtualisation.libvirtd import libvirtd
from nix_scribe.tools.eval import NixEvalResult


def _enable_unit(root: Path, unit: str, target: str = "multi-user.target") -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text(f"[Unit]\nDescription={unit}\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _write_file(root: Path, rel_path: str, content: str = "") -> None:
    path = root / rel_path.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_libvirtd_scanner_discovered() -> None:
    assert "virtualisation.libvirtd" in ScannerLoader().discover()


def test_libvirtd_scanner_empty(tmp_path: Path) -> None:
    assert libvirtd.scan(SystemContext(tmp_path)) is None


def test_libvirtd_scanner_config_without_enabled_unit_returns_none(
    tmp_path: Path,
) -> None:
    _write_file(tmp_path, "/etc/libvirt/qemu.conf", 'user = "libvirt-qemu"\n')
    _write_file(tmp_path, "/etc/qemu/bridge.conf", "allow virbr0\n")
    assert libvirtd.scan(SystemContext(tmp_path)) is None


def test_libvirtd_scanner_masked_unit_returns_none(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "libvirtd.service")
    (tmp_path / "etc" / "systemd" / "system" / "libvirtd.service").symlink_to(
        "/dev/null"
    )
    assert libvirtd.scan(SystemContext(tmp_path)) is None


def test_libvirtd_scanner_monolithic_service_minimal(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "libvirtd.service")

    mod = libvirtd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.qemu is None
    assert mod.allowedBridges == []
    assert mod.onBoot is None
    assert mod.onShutdown is None
    assert mod.nss_enable is None
    assert mod.nss_enableGuest is None
    assert mod.dbus_enable is None
    assert mod.resolve_claims() == {"libvirt", "qemu"}


def test_libvirtd_scanner_modular_virtqemud_socket(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "virtqemud.socket", target="sockets.target")

    mod = libvirtd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_libvirtd_scanner_full_configuration(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "libvirtd.socket", target="sockets.target")
    _write_file(
        tmp_path,
        "/etc/default/libvirt-guests",
        """\
ON_BOOT=ignore
ON_SHUTDOWN=shutdown
PARALLEL_SHUTDOWN=4
SHUTDOWN_TIMEOUT=120
START_DELAY=5
""",
    )
    _write_file(
        tmp_path,
        "/etc/qemu/bridge.conf",
        """\
# allow host bridges
allow virbr0
allow br0
allow virbr0
""",
    )
    _write_file(
        tmp_path, "/etc/libvirt/network.conf", 'firewall_backend = "nftables"\n'
    )
    _write_file(tmp_path, "/etc/libvirt/qemu.conf", 'user = "libvirt-qemu"\n')
    _write_file(
        tmp_path,
        "/etc/nsswitch.conf",
        "hosts: files libvirt libvirt_guest dns\n",
    )
    _write_file(tmp_path, "/usr/bin/swtpm", "")
    _write_file(tmp_path, "/usr/share/qemu/vhost-user/50-virtiofsd.json", "{}\n")
    _write_file(tmp_path, "/usr/sbin/libvirt-dbus", "")

    mod = libvirtd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.onBoot == "ignore"
    assert mod.onShutdown == "shutdown"
    assert mod.parallelShutdown == 4
    assert mod.shutdownTimeout == 120
    assert mod.startDelay == 5
    assert mod.allowedBridges == ["virbr0", "br0"]
    assert mod.firewallBackend == "nftables"
    assert mod.nss_enable is True
    assert mod.nss_enableGuest is True
    assert mod.dbus_enable is True

    assert mod.qemu is not None
    assert mod.qemu.runAsRoot is False
    assert mod.qemu.swtpm_enable is True
    assert mod.qemu.vhostUserPackages is not None

    assert mod.resolve_claims() == {
        "libvirt",
        "qemu",
        "swtpm",
        "virtiofsd",
        "libvirt-dbus",
    }

    cfg = emit_config(mod, source="virtualisation.libvirtd", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "libvirtd", "enable")).value is True
    assert cfg.get(("virtualisation", "libvirtd", "onBoot")).value == "ignore"
    assert cfg.get(("virtualisation", "libvirtd", "onShutdown")).value == "shutdown"
    assert cfg.get(("virtualisation", "libvirtd", "parallelShutdown")).value == 4
    assert cfg.get(("virtualisation", "libvirtd", "shutdownTimeout")).value == 120
    assert cfg.get(("virtualisation", "libvirtd", "startDelay")).value == 5
    assert cfg.get(("virtualisation", "libvirtd", "allowedBridges")).value == [
        "virbr0",
        "br0",
    ]
    assert (
        cfg.get(("virtualisation", "libvirtd", "firewallBackend")).value == "nftables"
    )
    assert cfg.get(("virtualisation", "libvirtd", "nss", "enable")).value is True
    assert cfg.get(("virtualisation", "libvirtd", "nss", "enableGuest")).value is True
    assert cfg.get(("virtualisation", "libvirtd", "dbus", "enable")).value is True
    assert cfg.get(("virtualisation", "libvirtd", "qemu", "runAsRoot")).value is False
    assert (
        cfg.get(("virtualisation", "libvirtd", "qemu", "swtpm", "enable")).value is True
    )
    assert (
        cfg.get(("virtualisation", "libvirtd", "qemu", "vhostUserPackages")) is not None
    )


def test_libvirtd_scanner_sysconfig_root_user_and_libexec_virtiofsd(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path, "virtqemud.service")
    _write_file(
        tmp_path,
        "/etc/sysconfig/libvirt-guests",
        """\
ON_BOOT=invalid
ON_SHUTDOWN=suspend
PARALLEL_SHUTDOWN=-1
SHUTDOWN_TIMEOUT=notanint
""",
    )
    _write_file(tmp_path, "/etc/libvirt/qemu.conf", 'user = "root"\n')
    _write_file(tmp_path, "/etc/libvirt/network.conf", 'firewall_backend = "unknown"\n')
    _write_file(tmp_path, "/usr/libexec/virtiofsd", "")

    mod = libvirtd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.onBoot is None
    assert mod.onShutdown == "suspend"
    assert mod.parallelShutdown is None
    assert mod.shutdownTimeout is None
    assert mod.firewallBackend is None
    assert mod.qemu is not None
    assert mod.qemu.runAsRoot is True
    assert mod.qemu.vhostUserPackages is not None
    assert mod.resolve_claims() == {"libvirt", "qemu", "virtiofsd"}


@pytest.mark.nix_eval
def test_libvirtd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "libvirtd.service")
    _write_file(
        tmp_path,
        "/etc/default/libvirt-guests",
        "ON_BOOT=ignore\nON_SHUTDOWN=shutdown\nPARALLEL_SHUTDOWN=2\nSHUTDOWN_TIMEOUT=180\nSTART_DELAY=3\n",
    )
    _write_file(tmp_path, "/etc/qemu/bridge.conf", "allow virbr0\nallow br0\n")
    _write_file(
        tmp_path, "/etc/libvirt/network.conf", 'firewall_backend = "nftables"\n'
    )
    _write_file(tmp_path, "/etc/libvirt/qemu.conf", 'user = "qemu"\n')
    _write_file(
        tmp_path,
        "/etc/nsswitch.conf",
        "hosts: files libvirt libvirt_guest dns\n",
    )
    _write_file(tmp_path, "/usr/bin/swtpm", "")
    _write_file(tmp_path, "/usr/share/qemu/vhost-user/50-virtiofsd.json", "{}\n")
    _write_file(tmp_path, "/usr/bin/libvirt-dbus", "")

    mod = libvirtd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
