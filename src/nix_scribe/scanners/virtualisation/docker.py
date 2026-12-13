import logging
import os
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.json import parse_json
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.virtualisation.docker import Docker

logger = logging.getLogger(__name__)

docker = Scanner("virtualisation.docker", phase=ScannerPhase.NORMAL)

SERVICE_UNIT = "docker.service"
SOCKET_MASK_PATH = "/etc/systemd/system/docker.socket"
SOCKET_UNIT_PATHS = [
    "/lib/systemd/system/docker.socket",
    "/usr/lib/systemd/system/docker.socket",
    "/etc/systemd/system/docker.socket",
]
SOCKET_WANTS_PATHS = [
    "/etc/systemd/system/sockets.target.wants/docker.socket",
]
DAEMON_CONFIG_PATHS = ["/etc/docker/daemon.json"]

DEFAULT_LOG_DRIVER = "journald"
DEFAULT_LISTEN_OPTIONS = ["/run/docker.sock"]

VALID_STORAGE_DRIVERS = frozenset(
    {
        "aufs",
        "btrfs",
        "devicemapper",
        "overlay",
        "overlay2",
        "zfs",
    }
)

VALID_LOG_DRIVERS = frozenset(
    {
        "none",
        "json-file",
        "syslog",
        "journald",
        "gelf",
        "fluentd",
        "awslogs",
        "splunk",
        "etwlogs",
        "gcplogs",
        "local",
    }
)


def _is_masked_symlink(context: SystemContext, path: str) -> bool:
    if not context.is_symlink(path):
        return False
    target = context.readlink(path)
    return bool(target and (target == "/dev/null" or target.endswith("/dev/null")))


def _target_exists(context: SystemContext, path: str) -> bool:
    if not context.is_symlink(path):
        return context.path_exists(path)
    target = context.readlink(path)
    if not target or target == "/dev/null" or target.endswith("/dev/null"):
        return False
    if os.path.isabs(target):
        return context.path_exists(target)
    parent = os.path.dirname(path)
    return context.path_exists(os.path.normpath(f"{parent}/{target}"))


def _is_socket_enabled(context: SystemContext) -> bool:
    if _is_masked_symlink(context, SOCKET_MASK_PATH):
        return False
    if not any(context.path_exists(p) for p in SOCKET_UNIT_PATHS):
        return False
    return any(_target_exists(context, p) for p in SOCKET_WANTS_PATHS)


def _hosts_to_listen_options(hosts: list[Any]) -> list[str]:
    result: list[str] = []
    for entry in hosts:
        if not isinstance(entry, str):
            continue
        value = entry.strip()
        if not value:
            continue
        if value == "fd://":
            mapped = "/run/docker.sock"
        elif value.startswith("unix://"):
            path = value[len("unix://") :]
            mapped = "/run/docker.sock" if path == "/var/run/docker.sock" else path
        elif value.startswith("tcp://"):
            addr = value[len("tcp://") :]
            mapped = addr.lstrip(":") if addr.startswith(":") else addr
        else:
            logger.warning("Ignoring unsupported docker host entry: %r", value)
            continue

        if mapped and mapped not in result:
            result.append(mapped)
    return result


@docker.scanner()
def scan(context: SystemContext) -> Docker | None:
    if not context.systemctl.exists(SERVICE_UNIT):
        return None

    service_enabled = context.systemctl.is_enabled(SERVICE_UNIT)
    socket_enabled = _is_socket_enabled(context)
    if not service_enabled and not socket_enabled:
        return None

    mod = Docker(enable=True)
    if not service_enabled and socket_enabled:
        mod.enableOnBoot = False

    reader = ConfigReader(context, parse_json, normalize=False)
    settings = reader.read_merge_configs_from_paths_list(DAEMON_CONFIG_PATHS)

    if "storage-driver" in settings:
        storage_driver = settings["storage-driver"]
        if isinstance(storage_driver, str) and storage_driver in VALID_STORAGE_DRIVERS:
            mod.storageDriver = storage_driver
            del settings["storage-driver"]

    if "log-driver" in settings:
        log_driver = settings["log-driver"]
        if isinstance(log_driver, str) and log_driver in VALID_LOG_DRIVERS:
            if log_driver != DEFAULT_LOG_DRIVER:
                mod.logDriver = log_driver
            del settings["log-driver"]

    if "group" in settings:
        group = settings.pop("group")
        if group != "docker":
            logger.warning(
                "Omitting unsupported custom docker daemon group %r (NixOS pins group to 'docker')",
                group,
            )

    if "hosts" in settings:
        hosts = settings.pop("hosts")
        if isinstance(hosts, list):
            listen_options = _hosts_to_listen_options(hosts)
            if listen_options and listen_options != DEFAULT_LISTEN_OPTIONS:
                mod.listenOptions = listen_options

    if settings:
        mod.daemon_settings = settings

    return mod
