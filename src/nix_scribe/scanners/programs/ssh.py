"""Scan OpenSSH client configuration from `/etc/ssh/ssh_config` and drop-ins.

Maps non-default client directives (`ForwardX11 yes`, `AddKeysToAgent`, and
remaining custom directives) to `programs.ssh`. Distro `Include` directives,
stock `GlobalKnownHostsFile /etc/ssh/ssh_known_hosts`, and empty `Host *`
blocks are filtered out so default distro configs emit nothing.
"""

import os
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.openssh import parse_openssh_config
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.ssh import Ssh

ssh = Scanner("programs.ssh")

SSH_CONFIG_PATHS = [
    "/etc/ssh/ssh_config",
    "/etc/ssh/ssh_config.d",
]

KNOWN_CLIENT_DIRECTIVES = {
    "forwardx11",
    "forwardagent",
    "addkeystoagent",
}

DEFAULT_GLOBAL_KNOWN_HOSTS = "/etc/ssh/ssh_known_hosts"

# Systemd/distro vendor drop-ins that reference FHS paths (e.g. /usr/lib/systemd/systemd-ssh-proxy)
# which do not exist on NixOS.
IGNORED_DROPINS = {
    "20-systemd-ssh-proxy.conf",
}

SYSTEMD_SSH_PROXY_PATH = "/usr/lib/systemd/systemd-ssh-proxy"


@ssh.scanner()
def scan(context: SystemContext) -> Ssh | None:
    ssh_enabled = context.find_executable_path("ssh") is not None or any(
        context.path_exists(p) for p in SSH_CONFIG_PATHS
    )

    if not ssh_enabled:
        return None

    mod = Ssh()

    config_paths: list[str] = []
    for path in SSH_CONFIG_PATHS:
        if context.is_dir(path):
            for entry in sorted(context.list_files(path)):
                if os.path.basename(entry) not in IGNORED_DROPINS:
                    config_paths.append(entry)
        elif context.is_file(path):
            config_paths.append(path)

    reader = ConfigReader(context, parse_openssh_config)
    raw_config: dict[str, Any] = reader.read_merge_configs_from_paths_list(config_paths)

    if raw_config.get("ForwardX11") is True:
        mod.forwardX11 = True

    agent_active = (
        context.systemctl.is_enabled("ssh-agent")
        or context.systemctl.is_enabled("ssh-agent.socket")
        or str(raw_config.get("AddKeysToAgent", "")).lower()
        in ("yes", "true", "confirm", "1")
    )
    if agent_active:
        mod.startAgent = True

    extra_lines: list[str] = []
    for key, val in raw_config.items():
        key_lower = key.lower()
        if key_lower in KNOWN_CLIENT_DIRECTIVES:
            continue
        # Distro Include paths (e.g. /etc/ssh/ssh_config.d/*.conf or store paths)
        # are already merged by ConfigReader or do not exist on the target NixOS system.
        if key_lower == "include":
            continue
        # NixOS always includes /etc/ssh/ssh_known_hosts via programs.ssh.knownHosts.
        if (
            key_lower == "globalknownhostsfile"
            and str(val).strip() == DEFAULT_GLOBAL_KNOWN_HOSTS
        ):
            continue

        if isinstance(val, list):
            for item in val:
                if SYSTEMD_SSH_PROXY_PATH in str(item):
                    continue
                extra_lines.append(f"{key} {item}")
        else:
            if SYSTEMD_SSH_PROXY_PATH in str(val):
                continue
            extra_lines.append(f"{key} {val}")

    # Drop trailing empty Host * blocks left behind after filtering defaults and includes.
    while extra_lines and extra_lines[-1].strip().lower() == "host *":
        extra_lines.pop()

    if extra_lines:
        mod.extraConfig = "\n".join(extra_lines)

    if mod.forwardX11 is None and mod.startAgent is None and mod.extraConfig is None:
        return None

    return mod
