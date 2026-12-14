"""Scan Tailscale daemon configuration from `tailscaled.service` and env files.

Reads Debian/Ubuntu `/etc/default/tailscaled` and Fedora `/etc/sysconfig/tailscaled`,
lifting Go-style `FLAGS` and `TS_*` variables into dedicated `services.tailscale`
options and preserving unrecognized daemon flags in `extraDaemonFlags`.
"""

import logging
import shlex

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.environment import parse_environment
from nix_scribe.lib.parsers.kv import is_truthy
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.tailscale import Tailscale

logger = logging.getLogger(__name__)

tailscale = Scanner("services.tailscale", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["tailscaled.service"]

ENV_CONFIG_PATHS = [
    "/etc/default/tailscaled",
    "/etc/sysconfig/tailscaled",
]

DEFAULT_PORT = 41641
DEFAULT_INTERFACE_NAME = "tailscale0"
MIN_PORT = 0
MAX_PORT = 65535

TUN_FLAGS = ("--tun", "-tun")
PORT_FLAGS = ("--port", "-port")
NO_LOGS_FLAGS = ("--no-logs-no-support", "-no-logs-no-support")


def _parse_port(raw: str) -> int | None:
    stripped = raw.strip()
    if not stripped:
        return None
    try:
        port = int(stripped)
    except ValueError:
        logger.warning("Ignoring invalid tailscaled port: %r", raw)
        return None
    if not (MIN_PORT <= port <= MAX_PORT):
        logger.warning("Ignoring out-of-range tailscaled port: %d", port)
        return None
    return port


def _split_flag_value(token: str, names: tuple[str, ...]) -> tuple[bool, str | None]:
    """Matches exact flag or flag=value forms for Go flag-style options."""
    for name in names:
        if token == name:
            return True, None
        prefix = f"{name}="
        if token.startswith(prefix):
            return True, token[len(prefix) :]
    return False, None


def _parse_daemon_flags(
    raw_flags: str,
) -> tuple[int | None, str | None, bool, list[str]]:
    if not raw_flags.strip():
        return None, None, False, []

    try:
        tokens = shlex.split(raw_flags)
    except ValueError:
        logger.warning("Failed to tokenize tailscaled FLAGS: %r", raw_flags)
        return None, None, False, []

    port: int | None = None
    interface_name: str | None = None
    disable_upstream_logging = False
    extra_flags: list[str] = []

    idx = 0
    while idx < len(tokens):
        token = tokens[idx]

        matched, value = _split_flag_value(token, TUN_FLAGS)
        if matched:
            if value is None:
                if idx + 1 < len(tokens):
                    value = tokens[idx + 1]
                    idx += 2
                else:
                    idx += 1
                    continue
            else:
                idx += 1
            if value.strip():
                interface_name = value.strip()
            continue

        matched, value = _split_flag_value(token, PORT_FLAGS)
        if matched:
            if value is None:
                if idx + 1 < len(tokens):
                    value = tokens[idx + 1]
                    idx += 2
                else:
                    idx += 1
                    continue
            else:
                idx += 1
            parsed_port = _parse_port(value)
            if parsed_port is not None:
                port = parsed_port
            continue

        matched, value = _split_flag_value(token, NO_LOGS_FLAGS)
        if matched:
            disable_upstream_logging = True if value is None else is_truthy(value)
            idx += 1
            continue

        extra_flags.append(token)
        idx += 1

    return port, interface_name, disable_upstream_logging, extra_flags


@tailscale.scanner()
def scan(context: SystemContext) -> Tailscale | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    env_reader = ConfigReader(context, parse_environment, normalize=False)
    env_data = env_reader.read_merge_configs_from_paths_list(ENV_CONFIG_PATHS)

    mod = Tailscale(enable=True)

    port: int | None = None
    raw_port = env_data.get("PORT")
    if isinstance(raw_port, str):
        port = _parse_port(raw_port)

    raw_flags = env_data.get("FLAGS")
    flag_port: int | None = None
    interface_name: str | None = None
    flag_disable_upstream_logging = False
    extra_flags: list[str] = []
    if isinstance(raw_flags, str):
        (
            flag_port,
            interface_name,
            flag_disable_upstream_logging,
            extra_flags,
        ) = _parse_daemon_flags(raw_flags)

    # Upstream tailscaled.service passes $FLAGS after --port=${PORT}, so FLAGS takes precedence.
    if flag_port is not None:
        port = flag_port

    if port is not None and port != DEFAULT_PORT:
        mod.port = port

    if interface_name and interface_name != DEFAULT_INTERFACE_NAME:
        mod.interfaceName = interface_name

    raw_cert_uid = env_data.get("TS_PERMIT_CERT_UID")
    if isinstance(raw_cert_uid, str) and raw_cert_uid.strip():
        mod.permitCertUid = raw_cert_uid.strip()

    if is_truthy(env_data.get("TS_DISABLE_TAILDROP")):
        mod.disableTaildrop = True

    if (
        is_truthy(env_data.get("TS_NO_LOGS_NO_SUPPORT"))
        or flag_disable_upstream_logging
    ):
        mod.disableUpstreamLogging = True

    if extra_flags:
        mod.extraDaemonFlags = extra_flags

    return mod
