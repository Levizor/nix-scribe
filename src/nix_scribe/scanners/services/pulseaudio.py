"""Scanner for NixOS ``services.pulseaudio`` configuration.

Detects PulseAudio via system-wide or per-user systemd units and handles
cross-distro 32-bit library layouts. Yields when PipeWire already serves
system audio so NixOS does not fail on conflicting sound servers, while
still allowing compositor-only PipeWire to coexist with PulseAudio.
"""

import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import is_truthy
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.pulseaudio import (
    format_pulse_conf,
    parse_pulse_conf,
    parse_pulse_list,
    parse_pulse_port,
    parse_pulse_script,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.pulseaudio import Pulseaudio, PulseaudioTcp
from nix_scribe.scanners.services.pipewire import is_pipewire_audio_active

logger = logging.getLogger(__name__)

pulseaudio = Scanner("services.pulseaudio", phase=ScannerPhase.NORMAL)

PULSEAUDIO_SERVICE = "pulseaudio.service"
PULSEAUDIO_SOCKET = "pulseaudio.socket"

DAEMON_CONF = ("/etc/pulse/daemon.conf", "/etc/pulse/daemon.conf.d")
CLIENT_CONF = ("/etc/pulse/client.conf", "/etc/pulse/client.conf.d")
DEFAULT_PA = ("/etc/pulse/default.pa", "/etc/pulse/default.pa.d")
SYSTEM_PA = ("/etc/pulse/system.pa", "/etc/pulse/system.pa.d")

PULSE_32BIT_LIB_PATHS = [
    "/usr/lib32/libpulse.so.0",
    "/usr/lib32/alsa-lib/libasound_module_pcm_pulse.so",
    "/usr/lib/i386-linux-gnu/libpulse.so.0",
    "/usr/lib/i386-linux-gnu/alsa-lib/libasound_module_pcm_pulse.so",
]
PULSE_FEDORA_LIB_PAIRS = [
    ("/usr/lib64/libpulse.so.0", "/usr/lib/libpulse.so.0"),
    (
        "/usr/lib64/alsa-lib/libasound_module_pcm_pulse.so",
        "/usr/lib/alsa-lib/libasound_module_pcm_pulse.so",
    ),
]

# NixOS sets these daemon.config defaults via mkDefault; omit matching values.
NIXOS_DAEMON_DEFAULTS: dict[str, str] = {
    "flat-volumes": "no",
    "resample-method": "speex-float-5",
}
DEFAULT_LOG_LEVEL = "notice"


def _detect_pulseaudio_mode(context: SystemContext) -> tuple[bool, bool]:
    """Returns (active, system_wide)."""
    for system_wide, ctl in (
        (True, context.systemctl),
        (False, context.user_systemctl),
    ):
        if ctl.is_enabled(PULSEAUDIO_SERVICE) or (
            ctl.exists(PULSEAUDIO_SERVICE) and ctl.is_enabled(PULSEAUDIO_SOCKET)
        ):
            return True, system_wide
    return False, False


def _detect_support_32bit(context: SystemContext) -> bool:
    # Fedora splits 64-bit /usr/lib64 and 32-bit /usr/lib; require both paths so
    # Arch (/usr/lib64 -> lib) and Ubuntu (loader-only /usr/lib64) do not match.
    return any(context.is_file(path) for path in PULSE_32BIT_LIB_PATHS) or (
        context.has_separate_lib64()
        and any(
            context.is_file(lib64) and context.is_file(lib32)
            for lib64, lib32 in PULSE_FEDORA_LIB_PAIRS
        )
    )


def _apply_tcp_args(mod: Pulseaudio, args: dict[str, str]) -> None:
    tcp = mod.tcp if mod.tcp is not None else PulseaudioTcp(enable=True)
    tcp.enable = True
    if "port" in args:
        parsed_port = parse_pulse_port(args["port"])
        if parsed_port is not None:
            tcp.port = parsed_port
        else:
            logger.warning("Ignoring invalid PulseAudio TCP port: %r", args["port"])
    if is_truthy(args.get("auth-anonymous")):
        tcp.anonymousClients_allowAll = True
    if ranges := parse_pulse_list(args.get("auth-ip-acl", "")):
        tcp.anonymousClients_allowedIpRanges = ranges
    mod.tcp = tcp


@pulseaudio.scanner()
def scan(context: SystemContext) -> Pulseaudio | None:
    # NixOS forbids enabling both PipeWire audio and PulseAudio, whereas
    # compositor-only PipeWire (no ALSA/Pulse/JACK shim) may coexist.
    if is_pipewire_audio_active(context):
        return None

    active, system_wide = _detect_pulseaudio_mode(context)
    if not active:
        return None

    mod = Pulseaudio(enable=True)
    if system_wide:
        mod.systemWide = True
    if _detect_support_32bit(context):
        mod.support32Bit = True

    conf_reader = ConfigReader(
        context, parse_pulse_conf, normalize=False, suffix=".conf"
    )
    daemon_conf = conf_reader.read_shadowed_configs(
        [DAEMON_CONF[1]], base_files=[DAEMON_CONF[0]]
    )
    filtered: dict[str, str] = {}
    for key, value in daemon_conf.items():
        if system_wide and key == "system-instance":
            continue
        if system_wide and key == "log-level":
            if value and value != DEFAULT_LOG_LEVEL:
                mod.daemon_logLevel = value
            continue
        if NIXOS_DAEMON_DEFAULTS.get(key) != value:
            filtered[key] = value
    if filtered:
        mod.daemon_config = filtered

    client_conf = conf_reader.read_shadowed_configs(
        [CLIENT_CONF[1]], base_files=[CLIENT_CONF[0]]
    )
    # NixOS manages PulseAudio via systemd and prepends autospawn=no to client.conf.
    client_conf.pop("autospawn", None)
    if client_conf:
        mod.extraClientConf = format_pulse_conf(client_conf)

    pa_base, pa_dir = SYSTEM_PA if system_wide else DEFAULT_PA
    script_reader = ConfigReader(
        context, parse_pulse_script, normalize=False, suffix=".pa"
    )
    parsed_script = script_reader.read_shadowed_configs([pa_dir], base_files=[pa_base])

    for entry in parsed_script.get("modules", []):
        name = entry.get("name")
        if name == "module-zeroconf-publish":
            mod.zeroconf_publish_enable = True
        elif name == "module-zeroconf-discover":
            mod.zeroconf_discovery_enable = True
        elif name == "module-native-protocol-tcp":
            _apply_tcp_args(mod, entry.get("args", {}))

    return mod
