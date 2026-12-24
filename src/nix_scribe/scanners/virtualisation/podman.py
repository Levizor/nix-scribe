"""Scan Podman installation, Docker compatibility shims, and default network config.

Detects Podman via the `podman` executable or enabled `podman.{socket,service}` units
(Podman is daemonless, so binaries alone indicate usage). Detects `podman-docker` shims
across Ubuntu (`/usr/bin/docker` script) and Fedora/Arch (`/etc/profile.d/podman-docker.*`),
reads `/etc/containers/networks/podman.json` overrides, and skips Docker-compat options
when Docker itself is active to satisfy NixOS mutual-exclusion assertions. Common
`/etc/containers/*.conf` files belong to `virtualisation.containers`, not here.
"""

import posixpath
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.json import parse_json
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.systemd import parse_systemd_unit_files
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.virtualisation.podman import Podman

podman = Scanner("virtualisation.podman", phase=ScannerPhase.NORMAL)

PODMAN_EXECUTABLE = "podman"
PODMAN_SERVICE_UNIT = "podman.service"
PODMAN_SOCKET_UNIT = "podman.socket"
PODMAN_SOCKET_DROPIN_DIR = "/etc/systemd/system/podman.socket.d"

DOCKER_SERVICE_UNIT = "docker.service"
DOCKER_SOCKET_UNIT = "docker.socket"
DOCKER_SOCKET_PATHS = frozenset({"/run/docker.sock", "/var/run/docker.sock"})
DOCKER_COMPAT_PROFILE_PATHS = [
    "/etc/profile.d/podman-docker.sh",
    "/etc/profile.d/podman-docker.csh",
]
DOCKER_BIN_PATHS = [
    "/usr/bin/docker",
    "/bin/docker",
    "/usr/local/bin/docker",
]
MAX_SHIM_BYTES = 4096

DEFAULT_NETWORK_PATHS = ["/etc/containers/networks/podman.json"]
EPHEMERAL_NETWORK_KEYS = frozenset({"created", "id"})
NIXOS_DEFAULT_NETWORK_CONFIG: dict[str, Any] = {
    "dns_enabled": False,
    "driver": "bridge",
    "internal": False,
    "ipam_options": {"driver": "host-local"},
    "ipv6_enabled": False,
    "name": "podman",
    "network_interface": "podman0",
    "subnets": [{"gateway": "10.88.0.1", "subnet": "10.88.0.0/16"}],
}


def _docker_is_active(context: SystemContext) -> bool:
    return context.systemctl.exists(DOCKER_SERVICE_UNIT) and (
        context.systemctl.is_enabled(DOCKER_SERVICE_UNIT)
        or context.systemctl.is_enabled(DOCKER_SOCKET_UNIT)
    )


def _has_docker_compat(context: SystemContext) -> bool:
    for profile_path in DOCKER_COMPAT_PROFILE_PATHS:
        if not context.is_masked(profile_path) and context.is_file(profile_path):
            return True

    for bin_path in DOCKER_BIN_PATHS:
        if context.is_symlink(bin_path):
            target = context.readlink(bin_path, recursive=True)
            if target is not None and posixpath.basename(target) == PODMAN_EXECUTABLE:
                return True

        if context.is_file(bin_path):
            # Guard against reading multi-megabyte Docker ELF binaries; podman-docker ships a tiny shell shim.
            st = context.stat(bin_path)
            if st is not None and 0 < st.st_size <= MAX_SHIM_BYTES:
                raw = context.read_file_bytes(bin_path)
                if not raw.startswith(b"\x7fELF") and b"podman" in raw:
                    return True

    return False


def _has_docker_socket_dropin(context: SystemContext) -> bool:
    dropin_paths = context.list_files(PODMAN_SOCKET_DROPIN_DIR, suffix=".conf")
    if not dropin_paths:
        return False

    unit = parse_systemd_unit_files(context.read_file(p) for p in dropin_paths)
    for entry in unit.get_all("Socket", "Symlinks"):
        if any(token in DOCKER_SOCKET_PATHS for token in entry.split()):
            return True
    return any(
        entry in DOCKER_SOCKET_PATHS for entry in unit.get_all("Socket", "ListenStream")
    )


def _read_default_network_overrides(context: SystemContext) -> dict[str, Any]:
    reader = ConfigReader(context, parse_json, normalize=False)
    data = reader.read_merge_configs_from_paths_list(DEFAULT_NETWORK_PATHS)
    if not data:
        return {}

    overrides: dict[str, Any] = {}
    for key, value in data.items():
        if key in EPHEMERAL_NETWORK_KEYS:
            continue
        if (
            key in NIXOS_DEFAULT_NETWORK_CONFIG
            and value == NIXOS_DEFAULT_NETWORK_CONFIG[key]
        ):
            continue
        overrides[key] = value
    return overrides


@podman.scanner()
def scan(context: SystemContext) -> Podman | None:
    has_binary = context.find_executable_path(PODMAN_EXECUTABLE) is not None
    socket_enabled = context.systemctl.is_enabled(PODMAN_SOCKET_UNIT)
    service_enabled = context.systemctl.is_enabled(PODMAN_SERVICE_UNIT)
    if not has_binary and not socket_enabled and not service_enabled:
        return None

    mod = Podman(enable=True)

    # NixOS asserts dockerCompat and dockerSocket.enable cannot coexist with virtualisation.docker.enable.
    if not _docker_is_active(context):
        docker_compat = _has_docker_compat(context)
        if docker_compat:
            mod.dockerCompat = True

        if (docker_compat and socket_enabled) or _has_docker_socket_dropin(context):
            mod.dockerSocket_enable = True

    network_overrides = _read_default_network_overrides(context)
    if network_overrides:
        mod.defaultNetwork_settings = network_overrides

    return mod
