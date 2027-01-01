from typing import Any

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.firewall import apply_open_firewall
from nix_scribe.lib.parsers.openssh import parse_openssh_config
from nix_scribe.lib.scanner import Scanner
from nix_scribe.modules.nixos.services.openssh import OpenSSH

openssh = Scanner("services.openssh")

SSHD_UNIT_NAMES = ("sshd", "ssh", "ssh.socket")

SSHD_CONFIG_PATHS = [
    "/etc/ssh/sshd_config",
    "/etc/ssh/sshd_config.d",
]

SETTINGS_KEYS = {
    "AllowGroups",
    "AllowUsers",
    "Banner",
    "ChallengeResponseAuthentication",
    "DenyGroups",
    "DenyUsers",
    "GatewayPorts",
    "KbdInteractiveAuthentication",
    "LogLevel",
    "PasswordAuthentication",
    "PermitRootLogin",
    "PrintMotd",
    "StrictModes",
    "UseDns",
    "X11Forwarding",
}


def _infer_key_type(path: str) -> str:
    lower = path.lower()
    if "ed25519" in lower:
        return "ed25519"
    if "rsa" in lower:
        return "rsa"
    if "ecdsa" in lower:
        return "ecdsa"
    if "dsa" in lower:
        return "dsa"
    return "rsa"


@openssh.scanner()
def scan(
    context: SystemContext,
    diagnostics: Diagnostics | None = None,
) -> OpenSSH | None:
    # Debian/Ubuntu use ssh.service (with sshd.service as an alias symlink) or ssh.socket.
    if not any(context.systemctl.is_enabled(unit) for unit in SSHD_UNIT_NAMES):
        return None

    mod = OpenSSH(enable=True, ports=[])

    reader = ConfigReader(context, parse_openssh_config)
    raw_config = reader.read_merge_configs_from_paths_list(SSHD_CONFIG_PATHS)

    if "Port" in raw_config:
        ports_raw = raw_config["Port"]
        if isinstance(ports_raw, list):
            mod.ports = [int(p) for p in ports_raw if str(p).isdigit()]
        elif str(ports_raw).isdigit():
            mod.ports = [int(ports_raw)]

    if "HostKey" in raw_config:
        keys_raw = raw_config["HostKey"]
        if not isinstance(keys_raw, list):
            keys_raw = [keys_raw]
        host_keys = []
        for key_path in keys_raw:
            if isinstance(key_path, str) and key_path.strip():
                p = key_path.strip()
                host_keys.append({"path": p, "type": _infer_key_type(p)})
        if host_keys:
            mod.hostKeys = host_keys

    settings: dict[str, Any] = {}
    for key, val in raw_config.items():
        if key in SETTINGS_KEYS:
            # NixOS types services.openssh.settings.PermitRootLogin as an enum string, not bool.
            if key == "PermitRootLogin" and isinstance(val, bool):
                val = "yes" if val else "no"
            elif isinstance(val, list):
                val = list(dict.fromkeys(val))
            settings[key] = val

    if settings:
        mod.settings = settings

    # NixOS services.openssh.openFirewall defaults to true (opening configured ports or 22).
    apply_open_firewall(
        mod,
        context,
        [PortClaim("tcp", port) for port in dict.fromkeys(mod.ports or [22])],
        diagnostics=diagnostics,
    )

    return mod
