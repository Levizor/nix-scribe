from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.security.rtkit import rtkit
from nix_scribe.scanners.services.pipewire import pipewire
from nix_scribe.scanners.services.pulseaudio import pulseaudio
from nix_scribe.tools.eval import NixEvalResult

PIPEWIRE_CLOCK_CONF = """\
# Custom PipeWire clock settings
context.properties = {
    default.clock.rate          = 48000
    default.clock.allowed-rates = [ 44100 48000 96000 ]
    default.clock.quantum       = 512
}
"""

PIPEWIRE_CLIENT_CONF = """\
stream.properties = {
    resample.disable = true
}
"""

PIPEWIRE_PULSE_CONF = """\
pulse.rules = [
    {
        matches = [
            { application.process.binary = "my-app" }
        ]
        actions = {
            quirks = [ "force-s16-info" ]
        }
    }
]
"""

PIPEWIRE_JACK_CONF = """\
jack.properties = {
    jack.show-midi = false
}
"""

WIREPLUMBER_BLUEZ_CONF = """\
monitor.bluez.rules = [
    {
        matches = [
            {
                device.name = "~bluez_card.*"
                device.product.id = "0x0cd3"
                device.vendor.id = "usb:054c"
            }
        ]
        actions = {
            update-props = {
                bluez5.a2dp.ldac.quality = "hq"
            }
        }
    }
]
"""


def _create_user_unit(tmp_path: Path, unit: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=Test\n", encoding="utf-8")


def _enable_user_unit(tmp_path: Path, unit: str, wants: str) -> None:
    _create_user_unit(tmp_path, unit)
    wants_dir = tmp_path / "etc" / "systemd" / "user" / wants
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/user/{unit}")


def _create_system_unit(tmp_path: Path, unit: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=Test\n", encoding="utf-8")


def _enable_system_unit(tmp_path: Path, unit: str, wants: str) -> None:
    _create_system_unit(tmp_path, unit)
    wants_dir = tmp_path / "etc" / "systemd" / "system" / wants
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _setup_standard_desktop_pipewire(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "pipewire.service")
    _enable_user_unit(tmp_path, "pipewire.socket", "sockets.target.wants")
    _create_user_unit(tmp_path, "pipewire-pulse.service")
    _enable_user_unit(tmp_path, "pipewire-pulse.socket", "sockets.target.wants")
    _enable_user_unit(tmp_path, "wireplumber.service", "pipewire.service.wants")

    alsa_dir = tmp_path / "etc" / "alsa" / "conf.d"
    alsa_dir.mkdir(parents=True, exist_ok=True)
    (alsa_dir / "99-pipewire-default.conf").write_text(
        "pcm.!default { type pipewire }\n", encoding="utf-8"
    )


def test_pipewire_scanner_empty(tmp_path: Path) -> None:
    assert pipewire.scan(SystemContext(tmp_path)) is None


def test_pipewire_scanner_installed_but_disabled_or_masked(tmp_path: Path) -> None:
    _create_user_unit(tmp_path, "pipewire.service")
    _create_user_unit(tmp_path, "pipewire.socket")
    assert pipewire.scan(SystemContext(tmp_path)) is None

    _enable_user_unit(tmp_path, "pipewire.socket", "sockets.target.wants")
    etc_user = tmp_path / "etc" / "systemd" / "user"
    (etc_user / "pipewire.socket").symlink_to("/dev/null")
    assert pipewire.scan(SystemContext(tmp_path)) is None


def test_pipewire_scanner_standard_user_desktop(tmp_path: Path) -> None:
    _setup_standard_desktop_pipewire(tmp_path)

    mod = pipewire.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.systemWide is None
    assert mod.socketActivation is None
    assert mod.alsa_enable is True
    assert mod.alsa_support32Bit is None
    assert mod.pulse_enable is True
    assert mod.jack_enable is None
    assert mod.wireplumber is None
    assert mod.resolve_claims() == {"pipewire", "wireplumber"}

    cfg = emit_config(mod, source="services.pipewire", prefix=mod.prefix)
    assert cfg.get(("services", "pipewire", "enable")).value is True
    assert cfg.get(("services", "pipewire", "alsa", "enable")).value is True
    assert cfg.get(("services", "pipewire", "pulse", "enable")).value is True
    assert cfg.get(("services", "pipewire", "systemWide")) is None
    assert cfg.get(("services", "pipewire", "socketActivation")) is None


def test_pipewire_scanner_32bit_alsa_ubuntu_arch_fedora(tmp_path: Path) -> None:
    # Ubuntu i386 path
    ubuntu = tmp_path / "ubuntu"
    _setup_standard_desktop_pipewire(ubuntu)
    u_lib = ubuntu / "usr" / "lib" / "i386-linux-gnu" / "alsa-lib"
    u_lib.mkdir(parents=True)
    (u_lib / "libasound_module_pcm_pipewire.so").write_bytes(b"")
    mod_u = pipewire.scan(SystemContext(ubuntu))
    assert mod_u is not None
    assert mod_u.alsa_support32Bit is True

    # Arch lib32 path vs /usr/lib64 -> lib symlink (must NOT false-positive without lib32)
    arch_64_only = tmp_path / "arch64"
    _setup_standard_desktop_pipewire(arch_64_only)
    a_lib = arch_64_only / "usr" / "lib" / "alsa-lib"
    a_lib.mkdir(parents=True)
    (a_lib / "libasound_module_pcm_pipewire.so").write_bytes(b"")
    (arch_64_only / "usr" / "lib64").symlink_to("lib")
    mod_a64 = pipewire.scan(SystemContext(arch_64_only))
    assert mod_a64 is not None
    assert mod_a64.alsa_support32Bit is None

    a_lib32 = arch_64_only / "usr" / "lib32" / "alsa-lib"
    a_lib32.mkdir(parents=True)
    (a_lib32 / "libasound_module_pcm_pipewire.so").write_bytes(b"")
    mod_a32 = pipewire.scan(SystemContext(arch_64_only))
    assert mod_a32 is not None
    assert mod_a32.alsa_support32Bit is True

    # Fedora distinct /usr/lib64 and /usr/lib
    fedora = tmp_path / "fedora"
    _setup_standard_desktop_pipewire(fedora)
    f_lib64 = fedora / "usr" / "lib64" / "alsa-lib"
    f_lib32 = fedora / "usr" / "lib" / "alsa-lib"
    f_lib64.mkdir(parents=True)
    f_lib32.mkdir(parents=True)
    (f_lib64 / "libasound_module_pcm_pipewire.so").write_bytes(b"")
    (f_lib32 / "libasound_module_pcm_pipewire.so").write_bytes(b"")
    mod_f = pipewire.scan(SystemContext(fedora))
    assert mod_f is not None
    assert mod_f.alsa_support32Bit is True


def test_pipewire_scanner_jack_detection(tmp_path: Path) -> None:
    # Fedora /etc/ld.so.conf.d/pipewire-jack-x86_64.conf
    fedora = tmp_path / "fedora"
    _setup_standard_desktop_pipewire(fedora)
    ld_dir = fedora / "etc" / "ld.so.conf.d"
    ld_dir.mkdir(parents=True)
    (ld_dir / "pipewire-jack-x86_64.conf").write_text(
        "/usr/lib64/pipewire-0.3/jack/\n", encoding="utf-8"
    )
    mod_f = pipewire.scan(SystemContext(fedora))
    assert mod_f is not None
    assert mod_f.jack_enable is True

    # Arch /usr/lib/libjack.so.0 -> libjack.so.0.3.1612
    arch = tmp_path / "arch"
    _setup_standard_desktop_pipewire(arch)
    usr_lib = arch / "usr" / "lib"
    usr_lib.mkdir(parents=True, exist_ok=True)
    (usr_lib / "libjack.so.0.3.1612").write_bytes(b"")
    (usr_lib / "libjack.so.0").symlink_to("libjack.so.0.3.1612")
    mod_a = pipewire.scan(SystemContext(arch))
    assert mod_a is not None
    assert mod_a.jack_enable is True

    # Custom /etc/ld.so.conf.d/*.conf pointing to PipeWire JACK directory
    custom = tmp_path / "custom"
    _setup_standard_desktop_pipewire(custom)
    custom_ld = custom / "etc" / "ld.so.conf.d"
    custom_ld.mkdir(parents=True)
    (custom_ld / "99-audio.conf").write_text(
        "# comment\n/usr/lib/x86_64-linux-gnu/pipewire-0.3/jack\n", encoding="utf-8"
    )
    mod_c = pipewire.scan(SystemContext(custom))
    assert mod_c is not None
    assert mod_c.jack_enable is True

    # pw-jack binary alone must NOT trigger global jack.enable
    pw_jack_only = tmp_path / "pw_jack_only"
    _setup_standard_desktop_pipewire(pw_jack_only)
    usr_bin = pw_jack_only / "usr" / "bin"
    usr_bin.mkdir(parents=True)
    (usr_bin / "pw-jack").write_text("#!/bin/sh\n", encoding="utf-8")
    mod_pw = pipewire.scan(SystemContext(pw_jack_only))
    assert mod_pw is not None
    assert mod_pw.jack_enable is None


def test_pipewire_scanner_system_wide_no_socket_and_wireplumber_masked(
    tmp_path: Path,
) -> None:
    _enable_system_unit(tmp_path, "pipewire.service", "multi-user.target.wants")
    _create_system_unit(tmp_path, "pipewire.socket")
    _create_system_unit(tmp_path, "wireplumber.service")
    (tmp_path / "etc" / "systemd" / "system" / "wireplumber.service").symlink_to(
        "/dev/null"
    )

    mod = pipewire.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.systemWide is True
    assert mod.socketActivation is False
    assert mod.wireplumber is not None
    assert mod.wireplumber.enable is False
    assert mod.resolve_claims() == {"pipewire"}


def test_pipewire_scanner_extra_config_and_wireplumber_config(tmp_path: Path) -> None:
    _setup_standard_desktop_pipewire(tmp_path)

    pw_d = tmp_path / "etc" / "pipewire" / "pipewire.conf.d"
    client_d = tmp_path / "etc" / "pipewire" / "client.conf.d"
    pulse_d = tmp_path / "etc" / "pipewire" / "pipewire-pulse.conf.d"
    jack_d = tmp_path / "etc" / "pipewire" / "jack.conf.d"
    wp_d = tmp_path / "etc" / "wireplumber" / "wireplumber.conf.d"
    for d in (pw_d, client_d, pulse_d, jack_d, wp_d):
        d.mkdir(parents=True)

    (pw_d / "10-clock.conf").write_text(PIPEWIRE_CLOCK_CONF, encoding="utf-8")
    (pw_d / "99-broken.conf").write_text("{ broken", encoding="utf-8")
    (pw_d / "99-masked.conf").symlink_to("/dev/null")
    (client_d / "10-no-resample.conf").write_text(
        PIPEWIRE_CLIENT_CONF, encoding="utf-8"
    )
    (pulse_d / "15-quirk.conf").write_text(PIPEWIRE_PULSE_CONF, encoding="utf-8")
    (jack_d / "20-hide-midi.conf").write_text(PIPEWIRE_JACK_CONF, encoding="utf-8")
    (wp_d / "50-bluez.conf").write_text(WIREPLUMBER_BLUEZ_CONF, encoding="utf-8")

    # Legacy WirePlumber 0.4 Lua scripts must be ignored
    wp_lua = tmp_path / "etc" / "wireplumber" / "main.lua.d"
    wp_lua.mkdir(parents=True)
    (wp_lua / "50-alsa.lua").write_text("-- lua script\n", encoding="utf-8")

    mod = pipewire.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraConfig is not None
    assert mod.extraConfig.pipewire == {
        "10-clock": {
            "context.properties": {
                "default.clock.rate": 48000,
                "default.clock.allowed-rates": [44100, 48000, 96000],
                "default.clock.quantum": 512,
            }
        }
    }
    assert mod.extraConfig.client == {
        "10-no-resample": {"stream.properties": {"resample.disable": True}}
    }
    assert mod.extraConfig.pipewire_pulse == {
        "15-quirk": {
            "pulse.rules": [
                {
                    "matches": [{"application.process.binary": "my-app"}],
                    "actions": {"quirks": ["force-s16-info"]},
                }
            ]
        }
    }
    assert mod.extraConfig.jack == {
        "20-hide-midi": {"jack.properties": {"jack.show-midi": False}}
    }
    assert mod.wireplumber is not None
    assert mod.wireplumber.enable is None
    assert "50-bluez" in mod.wireplumber.extraConfig


def test_pipewire_coexists_with_rtkit_and_suppresses_pulseaudio(tmp_path: Path) -> None:
    _setup_standard_desktop_pipewire(tmp_path)
    _create_system_unit(tmp_path, "rtkit-daemon.service")
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")

    ctx = SystemContext(tmp_path)
    pw_mod = pipewire.scan(ctx)
    rt_mod = rtkit.scan(ctx)
    pa_mod = pulseaudio.scan(ctx)

    assert pw_mod is not None and pw_mod.enable is True
    assert rt_mod is not None and rt_mod.enable is True
    assert pa_mod is None


@pytest.mark.nix_eval
def test_pipewire_full_desktop_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _setup_standard_desktop_pipewire(tmp_path)
    u_lib = tmp_path / "usr" / "lib" / "i386-linux-gnu" / "alsa-lib"
    u_lib.mkdir(parents=True)
    (u_lib / "libasound_module_pcm_pipewire.so").write_bytes(b"")

    ld_dir = tmp_path / "etc" / "ld.so.conf.d"
    ld_dir.mkdir(parents=True)
    (ld_dir / "pipewire-jack-x86_64.conf").write_text(
        "/usr/lib64/pipewire-0.3/jack/\n", encoding="utf-8"
    )

    pw_d = tmp_path / "etc" / "pipewire" / "pipewire.conf.d"
    client_d = tmp_path / "etc" / "pipewire" / "client.conf.d"
    pulse_d = tmp_path / "etc" / "pipewire" / "pipewire-pulse.conf.d"
    jack_d = tmp_path / "etc" / "pipewire" / "jack.conf.d"
    wp_d = tmp_path / "etc" / "wireplumber" / "wireplumber.conf.d"
    for d in (pw_d, client_d, pulse_d, jack_d, wp_d):
        d.mkdir(parents=True)

    (pw_d / "10-clock.conf").write_text(PIPEWIRE_CLOCK_CONF, encoding="utf-8")
    (client_d / "10-no-resample.conf").write_text(
        PIPEWIRE_CLIENT_CONF, encoding="utf-8"
    )
    (pulse_d / "15-quirk.conf").write_text(PIPEWIRE_PULSE_CONF, encoding="utf-8")
    (jack_d / "20-hide-midi.conf").write_text(PIPEWIRE_JACK_CONF, encoding="utf-8")
    (wp_d / "50-bluez.conf").write_text(WIREPLUMBER_BLUEZ_CONF, encoding="utf-8")

    mod = pipewire.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_pipewire_system_wide_wireplumber_disabled_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_system_unit(tmp_path, "pipewire.service", "multi-user.target.wants")
    _create_system_unit(tmp_path, "pipewire.socket")
    _create_system_unit(tmp_path, "wireplumber.service")
    (tmp_path / "etc" / "systemd" / "system" / "wireplumber.service").symlink_to(
        "/dev/null"
    )

    mod = pipewire.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_pipewire_compositor_only_with_pulseaudio_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _create_user_unit(tmp_path, "pipewire.service")
    _enable_user_unit(tmp_path, "pipewire.socket", "sockets.target.wants")
    _create_user_unit(tmp_path, "pulseaudio.service")
    _enable_user_unit(tmp_path, "pulseaudio.socket", "sockets.target.wants")

    ctx = SystemContext(tmp_path)
    pw_mod = pipewire.scan(ctx)
    pa_mod = pulseaudio.scan(ctx)
    assert pw_mod is not None
    assert pa_mod is not None

    cfg = emit_config(pw_mod, source="services.pipewire", prefix=pw_mod.prefix)
    cfg.merge(emit_config(pa_mod, source="services.pulseaudio", prefix=pa_mod.prefix))

    result = assert_nix_evaluates(cfg)
    assert result.ok, result.stderr
