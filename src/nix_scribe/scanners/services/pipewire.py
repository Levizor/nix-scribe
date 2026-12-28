"""Scanner for NixOS ``services.pipewire`` configuration.

Detects PipeWire via system-wide or per-user systemd units, handles distro
layout differences for ALSA, JACK, and 32-bit compatibility libraries, and
exposes ``is_pipewire_audio_active`` so ``services.pulseaudio`` yields when
PipeWire serves system audio while still allowing compositor-only coexistence.
"""

import posixpath
from typing import Any

from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.spa_json import parse_spa_json
from nix_scribe.lib.parsers.text import parse_lines
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.lib.systemctl import Systemctl
from nix_scribe.modules.nixos.services.pipewire import (
    Pipewire,
    PipewireExtraConfig,
    PipewireWireplumber,
)

pipewire = Scanner("services.pipewire", phase=ScannerPhase.NORMAL)

PIPEWIRE_UNITS = ("pipewire.service", "pipewire.socket")
PIPEWIRE_PULSE_UNITS = ("pipewire-pulse.service", "pipewire-pulse.socket")
WIREPLUMBER_SERVICE = "wireplumber.service"

ALSA_CONFIG_PATHS = [
    "/etc/alsa/conf.d/99-pipewire-default.conf",
    "/etc/alsa/conf.d/50-pipewire.conf",
]
ALSA_32BIT_PLUGIN_PATHS = [
    "/usr/lib32/alsa-lib/libasound_module_pcm_pipewire.so",
    "/usr/lib/i386-linux-gnu/alsa-lib/libasound_module_pcm_pipewire.so",
]
ALSA_FEDORA_PLUGINS = (
    "/usr/lib64/alsa-lib/libasound_module_pcm_pipewire.so",
    "/usr/lib/alsa-lib/libasound_module_pcm_pipewire.so",
)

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


def _unit_state(ctl: Systemctl, units: tuple[str, str]) -> tuple[bool, bool, bool]:
    svc, sock = units
    svc_on = ctl.is_enabled(svc)
    sock_on = ctl.exists(svc) and ctl.is_enabled(sock)
    return (svc_on or sock_on), svc_on, sock_on


def _detect_pipewire_mode(
    context: SystemContext,
) -> tuple[Systemctl, bool, bool, bool] | None:
    # Desktop distros run PipeWire via user units, whereas system-wide hosts
    # enable system units; check system first so explicit systemWide wins.
    for system_wide, ctl in (
        (True, context.systemctl),
        (False, context.user_systemctl),
    ):
        active, svc, sock = _unit_state(ctl, PIPEWIRE_UNITS)
        if active:
            return ctl, system_wide, svc, sock
    return None


def _detect_alsa_enabled(context: SystemContext) -> bool:
    return any(
        context.is_file(p) and not context.is_masked(p) for p in ALSA_CONFIG_PATHS
    )


def _detect_jack_enabled(context: SystemContext) -> bool:
    # NixOS jack.enable replaces libjack globally via LD_LIBRARY_PATH, so only
    # match system-wide linker overrides and ignore standalone pw-jack wrappers.
    conf_files = context.list_files(LD_SO_CONF_DIR, suffix=CONF_SUFFIX)
    if any(posixpath.basename(p).startswith("pipewire-jack") for p in conf_files):
        return True
    ld_conf = ConfigReader(
        context, lambda content: {"paths": parse_lines(content)}, normalize=False
    )
    ld_paths = ld_conf.read_merge_configs_from_paths_list(conf_files).get("paths", [])
    if any("pipewire" in p and "jack" in p for p in ld_paths):
        return True
    if not context.is_symlink(LIBJACK_SONAME_PATH):
        return False
    target = context.readlink(LIBJACK_SONAME_PATH, recursive=True) or ""
    return "pipewire" in target or posixpath.basename(target).startswith(
        "libjack.so.0.3."
    )


def is_pipewire_audio_active(context: SystemContext) -> bool:
    """Returns True when PipeWire is active as the system audio server."""
    mode = _detect_pipewire_mode(context)
    return mode is not None and (
        _detect_alsa_enabled(context)
        or _unit_state(mode[0], PIPEWIRE_PULSE_UNITS)[0]
        or _detect_jack_enabled(context)
    )


def _scan_spa_json_dropins(
    context: SystemContext, reader: ConfigReader, directory: str
) -> dict[str, dict[str, Any]]:
    return {
        stem: parsed
        for path in context.list_files(directory, suffix=CONF_SUFFIX)
        if (stem := posixpath.basename(path).removesuffix(CONF_SUFFIX))
        and (parsed := reader.read_config(path))
    }


@pipewire.scanner()
def scan(context: SystemContext) -> Pipewire | None:
    mode = _detect_pipewire_mode(context)
    if mode is None:
        return None
    ctl, system_wide, svc_on, sock_on = mode

    mod = Pipewire(
        enable=True,
        systemWide=True if system_wide else None,
        socketActivation=False if (svc_on and not sock_on) else None,
        pulse_enable=True if _unit_state(ctl, PIPEWIRE_PULSE_UNITS)[0] else None,
        jack_enable=True if _detect_jack_enabled(context) else None,
    )
    if _detect_alsa_enabled(context):
        mod.alsa_enable = True
        # Fedora splits 64-bit /usr/lib64 and 32-bit /usr/lib; check both so Arch
        # (/usr/lib64 -> lib) and Ubuntu (loader-only /usr/lib64) do not match.
        if any(context.is_file(p) for p in ALSA_32BIT_PLUGIN_PATHS) or (
            context.has_separate_lib64()
            and all(context.is_file(p) for p in ALSA_FEDORA_PLUGINS)
        ):
            mod.alsa_support32Bit = True

    spa_reader = ConfigReader(context, parse_spa_json, normalize=False)
    if extra := {
        field: dropins
        for field, directory in EXTRA_CONFIG_DIRS.items()
        if (dropins := _scan_spa_json_dropins(context, spa_reader, directory))
    }:
        mod.extraConfig = PipewireExtraConfig(**extra)

    # NixOS enables WirePlumber by default with PipeWire, so only emit enable=false
    # when explicitly masked or disabled.
    if ctl.is_masked(WIREPLUMBER_SERVICE) or ctl.is_disabled(WIREPLUMBER_SERVICE):
        mod.wireplumber = PipewireWireplumber(enable=False)
    else:
        mod.claim("wireplumber")
        # NixOS wireplumber.extraConfig expects SPA-JSON; ignore legacy Lua scripts.
        if wp := _scan_spa_json_dropins(context, spa_reader, WIREPLUMBER_CONF_DIR):
            mod.wireplumber = PipewireWireplumber(extraConfig=wp)

    return mod
