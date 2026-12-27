"""Scan OpenSSH client configuration from `/etc/ssh/ssh_config` and `.conf` drop-ins.

Maps non-default global directives (`ForwardX11 yes`, `AddKeysToAgent`, and
remaining custom directives/blocks) to `programs.ssh`. Distro `Include` lines,
stock `GlobalKnownHostsFile /etc/ssh/ssh_known_hosts`, empty `Host`/`Match`
blocks, and systemd's `systemd-ssh-proxy` drop-in/blocks (handled natively on
NixOS via `programs.ssh.systemd-ssh-proxy.enable`, default `true`) are skipped.
"""

import posixpath
import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.openssh import (
    OpenSshBlock,
    OpenSshDirective,
    parse_openssh_blocks,
)
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.ssh import Ssh

ssh = Scanner("programs.ssh")

SSH_CONFIG_FILE = "/etc/ssh/ssh_config"
SSH_CONFIG_DROPIN_DIR = "/etc/ssh/ssh_config.d"

KNOWN_CLIENT_DIRECTIVES = frozenset(
    {
        "forwardx11",
        "forwardagent",
        "addkeystoagent",
    }
)

DEFAULT_GLOBAL_KNOWN_HOSTS = "/etc/ssh/ssh_known_hosts"

# NixOS enables systemd-ssh-proxy by default via programs.ssh.systemd-ssh-proxy.enable
# and includes its store-path drop-in; distro drop-ins hardcode FHS paths.
IGNORED_DROPINS = frozenset(
    {
        "20-systemd-ssh-proxy.conf",
        "30-libvirt-ssh-proxy.conf",
    }
)

_SYSTEMD_SSH_PROXY_RE = re.compile(
    r"(?:^|\s|[\"'])(?:/[^\s\"']*?)?/(?:systemd/systemd-ssh-proxy|libvirt-ssh-proxy)(?:\s|[\"']|$)"
)


def _is_systemd_ssh_proxy_directive(directive: OpenSshDirective) -> bool:
    return (
        directive.key.lower() == "proxycommand"
        and _SYSTEMD_SSH_PROXY_RE.search(directive.raw_value) is not None
    )


def _is_wildcard_scope(block: OpenSshBlock) -> bool:
    return block.keyword is None or (block.keyword == "Host" and block.pattern == "*")


def _format_directive(directive: OpenSshDirective) -> str:
    if directive.raw_value:
        return f"{directive.key} {directive.raw_value}"
    return directive.key


@ssh.scanner()
def scan(context: SystemContext) -> Ssh | None:
    ssh_enabled = (
        context.find_executable_path("ssh") is not None
        or context.path_exists(SSH_CONFIG_FILE)
        or context.path_exists(SSH_CONFIG_DROPIN_DIR)
    )

    if not ssh_enabled:
        return None

    mod = Ssh()

    # Distro ssh_config files use `Include /etc/ssh/ssh_config.d/*.conf`.
    dropin_paths = [
        path
        for path in context.list_files(SSH_CONFIG_DROPIN_DIR, suffix=".conf")
        if posixpath.basename(path) not in IGNORED_DROPINS
    ]

    reader = ConfigReader(context, parse_openssh_blocks, normalize=False)
    parsed = reader.read_merge_configs_from_paths_list([SSH_CONFIG_FILE, *dropin_paths])
    blocks: list[OpenSshBlock] = parsed.get("blocks", [])

    forward_x11: bool | None = None
    add_keys_to_agent: str | None = None
    extra_lines: list[str] = []

    for block in blocks:
        # Drop entire Host/Match blocks referencing systemd-ssh-proxy so companion
        # directives (StrictHostKeyChecking no, UserKnownHostsFile /dev/null) do not leak.
        if block.keyword is not None and any(
            _is_systemd_ssh_proxy_directive(d) for d in block.directives
        ):
            continue

        wildcard = _is_wildcard_scope(block)
        block_lines: list[str] = []

        for directive in block.directives:
            key_lower = directive.key.lower()

            if wildcard and key_lower in KNOWN_CLIENT_DIRECTIVES:
                if key_lower == "forwardx11":
                    forward_x11 = directive.value is True
                elif key_lower == "addkeystoagent":
                    add_keys_to_agent = directive.raw_value
                continue

            # Distro Include paths (e.g. /etc/ssh/ssh_config.d/*.conf or store paths)
            # are already merged above or do not exist on the target NixOS system.
            if key_lower == "include":
                continue

            # NixOS always includes /etc/ssh/ssh_known_hosts via programs.ssh.knownHosts.
            if (
                key_lower == "globalknownhostsfile"
                and directive.raw_value == DEFAULT_GLOBAL_KNOWN_HOSTS
            ):
                continue

            if _is_systemd_ssh_proxy_directive(directive):
                continue

            block_lines.append(_format_directive(directive))

        if block_lines:
            if block.keyword is not None:
                extra_lines.append(f"{block.keyword} {block.pattern}")
            extra_lines.extend(block_lines)

    if forward_x11 is True:
        mod.forwardX11 = True

    agent_active = (
        context.systemctl.is_enabled("ssh-agent")
        or context.systemctl.is_enabled("ssh-agent.socket")
        or (add_keys_to_agent or "").lower() in ("yes", "true", "confirm", "1")
    )
    if agent_active:
        mod.startAgent = True

    if extra_lines:
        mod.extraConfig = "\n".join(extra_lines)

    if mod.forwardX11 is None and mod.startAgent is None and mod.extraConfig is None:
        return None

    return mod
