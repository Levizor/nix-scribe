import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.spa_json import parse_spa_json
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.lib.systemctl import Systemctl
from nix_scribe.modules.nixos.services.pipewire import (
    Pipewire,
    PipewireExtraConfig,
    PipewireWireplumber,
)

logger = logging.getLogger(__name__)

pipewire = Scanner("services.pipewire", phase=ScannerPhase.NORMAL)

PIPEWIRE_SERVICE = "pipewire.service"
PIPEWIRE_SOCKET = "pipewire.socket"
PIPEWIRE_PULSE_SERVICE = "pipewire-pulse.service"
PIPEWIRE_PULSE_SOCKET = "pipewire-pulse.socket"
WIREPLUMBER_SERVICE = "wireplumber.service"

ALSA_CONFIG_PATHS = [
    "/etc/alsa/conf.d/99-pipewire-default.conf",
    "/etc/alsa/conf.d/50-pipewire.conf",
]

ALSA_32BIT_PLUGIN_PATHS = [
    "/usr/lib32/alsa-lib/libasound_module_pcm_pipewire.so",
    "/usr/lib/i386-linux-gnu/alsa-lib/libasound_module_pcm_pipewire.so",
]
ALSA_FEDORA_64BIT_PLUGIN = "/usr/lib64/alsa-lib/libasound_module_pcm_pipewire.so"
ALSA_FEDORA_32BIT_PLUGIN = "/usr/lib/alsa-lib/libasound_module_pcm_pipewire.so"

LD_SO_CONF_DIR = "/etc/ld.so.conf.d"
LIBJACK_SONAME_PATH = "/usr/lib/libjack.so.0"

EXTRA_CONFIG_DIRS: dict[str, str] = {
    "pipewire": "/etc/pipewire/pipewire.conf.d",
    "client": "/etc/pipewire/client.conf.d",
    "jack": "/etc/pipewire/jack.conf.d",
    "pipewire_pulse": "/etc/pipewire/pipewire-pulse.conf.d",
}
WIREPLUMBER_CONF_DIR = "/etc/wireplumber/wireplumber.conf.d"
CONF_SUFFIX = ".conf"


def _detect_unit_state(
    ctl: Systemctl,
    service_unit: str,
    socket_unit: str,
) -> tuple[bool, bool, bool]:
    """Returns (active, service_enabled, socket_enabled) for a service/socket pair."""
    service_enabled = ctl.is_enabled(service_unit)
    service_exists = ctl.exists(service_unit)
    socket_enabled = service_exists and ctl.is_enabled(socket_unit)
    return (service_enabled or socket_enabled), service_enabled, socket_enabled


def _detect_pipewire_mode(
    context: SystemContext,
) -> tuple[bool, bool, bool, bool]:
    """Returns (active, system_wide, service_enabled, socket_enabled)."""
    sys_active, sys_svc, sys_sock = _detect_unit_state(
        context.systemctl, PIPEWIRE_SERVICE, PIPEWIRE_SOCKET
    )
    if sys_active:
        return True, True, sys_svc, sys_sock

    usr_active, usr_svc, usr_sock = _detect_unit_state(
        context.user_systemctl, PIPEWIRE_SERVICE, PIPEWIRE_SOCKET
    )
    if usr_active:
        return True, False, usr_svc, usr_sock

    return False, False, False, False


def _detect_alsa_enabled(context: SystemContext) -> bool:
    return any(
        context.is_file(path) and not context.is_masked(path)
        for path in ALSA_CONFIG_PATHS
    )


def _detect_alsa_32bit(context: SystemContext) -> bool:
    if any(context.is_file(path) for path in ALSA_32BIT_PLUGIN_PATHS):
        return True

    if (
        not context.is_symlink("/usr/lib64")
        and context.is_file(ALSA_FEDORA_64BIT_PLUGIN)
        and context.is_file(ALSA_FEDORA_32BIT_PLUGIN)
    ):
        return True

    return False


def _detect_pulse_enabled(context: SystemContext, *, system_wide: bool) -> bool:
    ctl = context.systemctl if system_wide else context.user_systemctl
    active, _, _ = _detect_unit_state(
        ctl, PIPEWIRE_PULSE_SERVICE, PIPEWIRE_PULSE_SOCKET
    )
    return active


def _detect_jack_enabled(context: SystemContext) -> bool:
    if context.is_dir(LD_SO_CONF_DIR):
        for filename in context.list_directory(LD_SO_CONF_DIR):
            if not filename.endswith(CONF_SUFFIX):
                continue
            file_path = f"{LD_SO_CONF_DIR}/{filename}"
            if context.is_masked(file_path) or not context.is_file(file_path):
                continue
            if filename.startswith("pipewire-jack"):
                return True
            try:
                content = context.read_file(file_path)
            except (OSError, UnicodeDecodeError) as e:
                logger.warning("Failed to read %s: %s", file_path, e)
                continue
            for raw_line in content.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if "pipewire" in line and "jack" in line:
                    return True

    if context.is_symlink(LIBJACK_SONAME_PATH):
        target = context.readlink(LIBJACK_SONAME_PATH, recursive=True)
        if target and (
            "pipewire" in target
            or target.rsplit("/", 1)[-1].startswith("libjack.so.0.3.")
        ):
            return True

    return False


def is_pipewire_audio_active(context: SystemContext) -> bool:
    """Returns True when PipeWire is enabled and configured as the system audio server."""
    active, system_wide, _, _ = _detect_pipewire_mode(context)
    if not active:
        return False
    return (
        _detect_alsa_enabled(context)
        or _detect_pulse_enabled(context, system_wide=system_wide)
        or _detect_jack_enabled(context)
    )


def _scan_spa_json_dropins(
    context: SystemContext,
    directory: str,
) -> dict[str, dict[str, Any]]:
    if not context.is_dir(directory):
        return {}

    reader = ConfigReader(context, parse_spa_json, normalize=False)
    dropins: dict[str, dict[str, Any]] = {}

    for filename in context.list_directory(directory):
        if not filename.endswith(CONF_SUFFIX):
            continue
        stem = filename.removesuffix(CONF_SUFFIX)
        if not stem:
            continue
        file_path = f"{directory}/{filename}"
        if context.is_masked(file_path) or not context.is_file(file_path):
            continue
        parsed = reader.read_config(file_path)
        if parsed:
            dropins[stem] = parsed

    return dropins


@pipewire.scanner()
def scan(context: SystemContext) -> Pipewire | None:
    active, system_wide, service_enabled, socket_enabled = _detect_pipewire_mode(
        context
    )
    if not active:
        return None

    mod = Pipewire(enable=True)
    if system_wide:
        mod.systemWide = True
    if service_enabled and not socket_enabled:
        mod.socketActivation = False

    if _detect_alsa_enabled(context):
        mod.alsa_enable = True
        if _detect_alsa_32bit(context):
            mod.alsa_support32Bit = True

    if _detect_pulse_enabled(context, system_wide=system_wide):
        mod.pulse_enable = True

    if _detect_jack_enabled(context):
        mod.jack_enable = True

    extra_config = PipewireExtraConfig()
    has_extra_config = False
    for field_name, directory in EXTRA_CONFIG_DIRS.items():
        dropins = _scan_spa_json_dropins(context, directory)
        if dropins:
            setattr(extra_config, field_name, dropins)
            has_extra_config = True
    if has_extra_config:
        mod.extraConfig = extra_config

    ctl = context.systemctl if system_wide else context.user_systemctl
    wireplumber_disabled = ctl.is_masked(WIREPLUMBER_SERVICE) or ctl.is_disabled(
        WIREPLUMBER_SERVICE
    )
    wireplumber_dropins = _scan_spa_json_dropins(context, WIREPLUMBER_CONF_DIR)

    if wireplumber_disabled:
        mod.wireplumber = PipewireWireplumber(enable=False)
    else:
        mod.claim("wireplumber")
        if wireplumber_dropins:
            mod.wireplumber = PipewireWireplumber(extraConfig=wireplumber_dropins)

    return mod
