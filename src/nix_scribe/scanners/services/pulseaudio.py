import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import is_truthy
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.pulseaudio import parse_pulse_conf, parse_pulse_script
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.lib.systemctl import Systemctl
from nix_scribe.modules.nixos.services.pulseaudio import Pulseaudio, PulseaudioTcp
from nix_scribe.scanners.services.pipewire import is_pipewire_audio_active

logger = logging.getLogger(__name__)

pulseaudio = Scanner("services.pulseaudio", phase=ScannerPhase.NORMAL)

PULSEAUDIO_SERVICE = "pulseaudio.service"
PULSEAUDIO_SOCKET = "pulseaudio.socket"

DAEMON_CONF_PATHS = ["/etc/pulse/daemon.conf", "/etc/pulse/daemon.conf.d"]
CLIENT_CONF_PATHS = ["/etc/pulse/client.conf", "/etc/pulse/client.conf.d"]
DEFAULT_PA_PATHS = ["/etc/pulse/default.pa", "/etc/pulse/default.pa.d"]
SYSTEM_PA_PATHS = ["/etc/pulse/system.pa", "/etc/pulse/system.pa.d"]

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

NIXOS_DAEMON_DEFAULTS: dict[str, str] = {
    "flat-volumes": "no",
    "resample-method": "speex-float-5",
}
DEFAULT_LOG_LEVEL = "notice"


def _is_unit_active(ctl: Systemctl) -> bool:
    if ctl.is_enabled(PULSEAUDIO_SERVICE):
        return True
    if not ctl.exists(PULSEAUDIO_SERVICE):
        return False
    return ctl.is_enabled(PULSEAUDIO_SOCKET)


def _detect_pulseaudio_mode(context: SystemContext) -> tuple[bool, bool]:
    """Returns (active, system_wide)."""
    if _is_unit_active(context.systemctl):
        return True, True
    if _is_unit_active(context.user_systemctl):
        return True, False
    return False, False


def _detect_support_32bit(context: SystemContext) -> bool:
    if any(context.is_file(path) for path in PULSE_32BIT_LIB_PATHS):
        return True

    if not context.is_symlink("/usr/lib64"):
        for lib64_path, lib32_path in PULSE_FEDORA_LIB_PAIRS:
            if context.is_file(lib64_path) and context.is_file(lib32_path):
                return True

    return False


def _parse_port(raw: str) -> int | None:
    try:
        port = int(raw.strip())
    except ValueError:
        return None
    if 0 <= port <= 65535:
        return port
    return None


@pulseaudio.scanner()
def scan(context: SystemContext) -> Pulseaudio | None:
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

    daemon_conf = conf_reader.read_merge_configs_from_paths_list(DAEMON_CONF_PATHS)
    if daemon_conf:
        filtered: dict[str, str] = {}
        for key, value in daemon_conf.items():
            if system_wide and key == "system-instance":
                continue
            if system_wide and key == "log-level":
                if value and value != DEFAULT_LOG_LEVEL:
                    mod.daemon_logLevel = value
                continue
            if NIXOS_DAEMON_DEFAULTS.get(key) == value:
                continue
            filtered[key] = value
        if filtered:
            mod.daemon_config = filtered

    client_conf = conf_reader.read_merge_configs_from_paths_list(CLIENT_CONF_PATHS)
    client_conf.pop("autospawn", None)
    if client_conf:
        mod.extraClientConf = "\n".join(
            f"{key} = {value}" for key, value in client_conf.items()
        )

    pa_paths = SYSTEM_PA_PATHS if system_wide else DEFAULT_PA_PATHS
    script_reader = ConfigReader(
        context, parse_pulse_script, normalize=False, suffix=".pa"
    )
    parsed_script = script_reader.read_merge_configs_from_paths_list(pa_paths)

    for entry in parsed_script.get("modules", []):
        name = entry.get("name")
        args = entry.get("args", {})
        if name == "module-zeroconf-publish":
            mod.zeroconf_publish_enable = True
        elif name == "module-zeroconf-discover":
            mod.zeroconf_discovery_enable = True
        elif name == "module-native-protocol-tcp":
            tcp = mod.tcp if mod.tcp is not None else PulseaudioTcp(enable=True)
            tcp.enable = True
            if "port" in args:
                parsed_port = _parse_port(args["port"])
                if parsed_port is not None:
                    tcp.port = parsed_port
                else:
                    logger.warning(
                        "Ignoring invalid PulseAudio TCP port: %r", args["port"]
                    )
            if "auth-anonymous" in args and is_truthy(args["auth-anonymous"]):
                tcp.anonymousClients_allowAll = True
            if "auth-ip-acl" in args:
                ranges = [
                    item.strip()
                    for item in args["auth-ip-acl"].split(";")
                    if item.strip()
                ]
                if ranges:
                    tcp.anonymousClients_allowedIpRanges = ranges
            mod.tcp = tcp

    return mod
