from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.pulseaudio import pulseaudio
from nix_scribe.tools.eval import NixEvalResult

CUSTOM_DAEMON_CONF = """\
# PulseAudio daemon config
; commented-out = yes
flat-volumes = no
resample-method = soxr-vhq
default-sample-rate = 48000
realtime-scheduling = yes
"""

CUSTOM_CLIENT_CONF = """\
autospawn = yes
default-server = unix:/run/pulse/native
enable-shm = no
"""

CUSTOM_DEFAULT_PA = """\
#!/usr/bin/pulseaudio -nF
.ifexists module-zeroconf-publish.so
load-module module-zeroconf-publish
.endif
load-module module-zeroconf-discover
load-module module-native-protocol-tcp port=4713 auth-anonymous=1 auth-ip-acl=127.0.0.1;192.168.1.0/24
"""


def _create_user_unit(tmp_path: Path, unit: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=PulseAudio\n", encoding="utf-8")


def _enable_user_unit(tmp_path: Path, unit: str, wants: str) -> None:
    _create_user_unit(tmp_path, unit)
    wants_dir = tmp_path / "etc" / "systemd" / "user" / wants
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/user/{unit}")


def _enable_system_unit(tmp_path: Path, unit: str, wants: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=PulseAudio\n", encoding="utf-8")
    wants_dir = tmp_path / "etc" / "systemd" / "system" / wants
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_pulseaudio_scanner_empty(tmp_path: Path) -> None:
    assert pulseaudio.scan(SystemContext(tmp_path)) is None


def test_pulseaudio_scanner_masked_returns_none(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")
    (tmp_path / "etc" / "systemd" / "user" / "pulseaudio.socket").symlink_to(
        "/dev/null"
    )
    assert pulseaudio.scan(SystemContext(tmp_path)) is None


def test_pulseaudio_scanner_user_mode_with_configs(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")

    pulse_dir = tmp_path / "etc" / "pulse"
    pulse_dir.mkdir(parents=True)
    (pulse_dir / "daemon.conf").write_text(CUSTOM_DAEMON_CONF, encoding="utf-8")
    (pulse_dir / "client.conf").write_text(CUSTOM_CLIENT_CONF, encoding="utf-8")
    (pulse_dir / "default.pa").write_text(CUSTOM_DEFAULT_PA, encoding="utf-8")

    lib32 = tmp_path / "usr" / "lib32"
    lib32.mkdir(parents=True)
    (lib32 / "libpulse.so.0").write_bytes(b"")

    mod = pulseaudio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.systemWide is None
    assert mod.support32Bit is True
    assert mod.daemon_config == {
        "resample-method": "soxr-vhq",
        "default-sample-rate": "48000",
        "realtime-scheduling": "yes",
    }
    assert mod.extraClientConf == (
        "default-server = unix:/run/pulse/native\nenable-shm = no"
    )
    assert mod.zeroconf_publish_enable is True
    assert mod.zeroconf_discovery_enable is True
    assert mod.tcp is not None
    assert mod.tcp.enable is True
    assert mod.tcp.port == 4713
    assert mod.tcp.anonymousClients_allowAll is True
    assert mod.tcp.anonymousClients_allowedIpRanges == [
        "127.0.0.1",
        "192.168.1.0/24",
    ]
    assert mod.resolve_claims() == {"pulseaudio"}

    cfg = emit_config(mod, source="services.pulseaudio", prefix=mod.prefix)
    assert cfg.get(("services", "pulseaudio", "enable")).value is True
    assert cfg.get(("services", "pulseaudio", "tcp", "port")).value == 4713


def test_pulseaudio_scanner_system_wide_mode(tmp_path: Path) -> None:
    _enable_system_unit(tmp_path, "pulseaudio.service", "sound.target.wants")

    pulse_dir = tmp_path / "etc" / "pulse"
    pulse_dir.mkdir(parents=True)
    (pulse_dir / "daemon.conf").write_text(
        "system-instance = yes\nlog-level = info\nresample-method = speex-float-5\n",
        encoding="utf-8",
    )
    (pulse_dir / "system.pa").write_text(
        "load-module module-native-protocol-tcp port=4713\n",
        encoding="utf-8",
    )

    mod = pulseaudio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.systemWide is True
    assert mod.daemon_logLevel == "info"
    assert mod.daemon_config == {}
    assert mod.tcp is not None
    assert mod.tcp.enable is True
    assert mod.tcp.port == 4713


def test_pulseaudio_scanner_yields_to_pipewire_audio(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")
    _create_user_unit(tmp_path, "pipewire.service")
    _enable_user_unit(tmp_path, "pipewire.socket", "sockets.target.wants")
    _create_user_unit(tmp_path, "pipewire-pulse.service")
    _enable_user_unit(tmp_path, "pipewire-pulse.socket", "sockets.target.wants")

    assert pulseaudio.scan(SystemContext(tmp_path)) is None


def test_pulseaudio_scanner_32bit_fedora_vs_arch_symlink(tmp_path: Path) -> None:
    arch = tmp_path / "arch"
    _create_user_unit(arch, "pulseaudio.service")
    _enable_user_unit(arch, "pulseaudio.socket", "sockets.target.wants")
    (arch / "usr" / "lib").mkdir(parents=True, exist_ok=True)
    (arch / "usr" / "lib" / "libpulse.so.0").write_bytes(b"")
    (arch / "usr" / "lib64").symlink_to("lib")
    mod_arch = pulseaudio.scan(SystemContext(arch))
    assert mod_arch is not None
    assert mod_arch.support32Bit is None

    fedora = tmp_path / "fedora"
    _create_user_unit(fedora, "pulseaudio.service")
    _enable_user_unit(fedora, "pulseaudio.socket", "sockets.target.wants")
    (fedora / "usr" / "lib").mkdir(parents=True, exist_ok=True)
    (fedora / "usr" / "lib64").mkdir(parents=True, exist_ok=True)
    (fedora / "usr" / "lib" / "libpulse.so.0").write_bytes(b"")
    (fedora / "usr" / "lib64" / "libpulse.so.0").write_bytes(b"")
    mod_fedora = pulseaudio.scan(SystemContext(fedora))
    assert mod_fedora is not None
    assert mod_fedora.support32Bit is True


@pytest.mark.nix_eval
def test_pulseaudio_user_mode_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")

    pulse_dir = tmp_path / "etc" / "pulse"
    pulse_dir.mkdir(parents=True)
    (pulse_dir / "daemon.conf").write_text(CUSTOM_DAEMON_CONF, encoding="utf-8")
    (pulse_dir / "client.conf").write_text(CUSTOM_CLIENT_CONF, encoding="utf-8")
    (pulse_dir / "default.pa").write_text(CUSTOM_DEFAULT_PA, encoding="utf-8")

    mod = pulseaudio.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_pulseaudio_system_wide_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_system_unit(tmp_path, "pulseaudio.service", "sound.target.wants")

    pulse_dir = tmp_path / "etc" / "pulse"
    pulse_dir.mkdir(parents=True)
    (pulse_dir / "daemon.conf").write_text(
        "system-instance = yes\nlog-level = info\n", encoding="utf-8"
    )
    (pulse_dir / "system.pa").write_text(
        "load-module module-native-protocol-tcp port=4713\n",
        encoding="utf-8",
    )

    mod = pulseaudio.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr
