"""Scan Cloudflare WARP daemon configuration from ``warp-svc.service`` and ``mdm.xml``.

Reads systemd unit overrides/drop-ins for ``WorkingDirectory=`` (mapped to ``rootDir``)
and ``<rootDir>/mdm.xml`` for ``override_warp_endpoint`` (mapped to ``udpPort``).
Runtime state files (``settings.json``, ``conf.json``) are ignored to avoid pinning
daemon-managed edge endpoints. Claims ``PortClaim("udp", port)`` dynamically because
upstream ``services.cloudflare-warp.openFirewall`` defaults to ``true``.
"""

import posixpath
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.networking import parse_host_port
from nix_scribe.lib.parsers.parser import ConfigReader, collect_shadowed_files
from nix_scribe.lib.parsers.plist import parse_plist_dict
from nix_scribe.lib.parsers.systemd import SystemdUnit, parse_systemd_unit_files
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.networking.firewall import PortClaim
from nix_scribe.modules.nixos.services.cloudflare_warp import CloudflareWarp

cloudflare_warp = Scanner("services.cloudflare_warp", phase=ScannerPhase.NORMAL)

UNIT_NAME = "warp-svc.service"
DEFAULT_ROOT_DIR = "/var/lib/cloudflare-warp"
DEFAULT_UDP_PORT = 2408

UNIT_BASE_FILES = [
    "/etc/systemd/system/warp-svc.service",
    "/run/systemd/system/warp-svc.service",
    "/usr/lib/systemd/system/warp-svc.service",
    "/lib/systemd/system/warp-svc.service",
]

UNIT_DROPIN_DIRS = [
    "/etc/systemd/system/warp-svc.service.d",
    "/run/systemd/system/warp-svc.service.d",
    "/usr/lib/systemd/system/warp-svc.service.d",
    "/lib/systemd/system/warp-svc.service.d",
]


def _read_systemd_unit(context: SystemContext) -> SystemdUnit:
    paths: list[str] = []
    for base_path in UNIT_BASE_FILES:
        if not (context.is_symlink(base_path) or context.path_exists(base_path)):
            continue
        if not context.is_masked(base_path) and context.is_file(base_path):
            paths.append(base_path)
        break

    paths.extend(collect_shadowed_files(context, UNIT_DROPIN_DIRS, suffix=".conf"))
    contents = [
        content for path in paths if (content := context.read_file(path)) is not None
    ]
    return parse_systemd_unit_files(contents)


def _extract_override_endpoint(mdm_data: dict[str, Any]) -> str | None:
    top_level = mdm_data.get("override_warp_endpoint")
    if isinstance(top_level, str) and top_level.strip():
        return top_level.strip()

    # Multi-org MDM files may wrap a single profile under <key>configs</key><array>.
    configs = mdm_data.get("configs")
    if isinstance(configs, list) and len(configs) == 1 and isinstance(configs[0], dict):
        nested = configs[0].get("override_warp_endpoint")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()

    return None


@cloudflare_warp.scanner()
def scan(context: SystemContext) -> CloudflareWarp | None:
    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    mod = CloudflareWarp(enable=True)

    unit = _read_systemd_unit(context)
    working_dir = unit.get("Service", "WorkingDirectory")
    if working_dir:
        cleaned_dir = working_dir.lstrip("-").strip()
        if cleaned_dir:
            mod.rootDir = cleaned_dir

    root_dir = mod.rootDir or DEFAULT_ROOT_DIR
    mdm_path = posixpath.join(root_dir, "mdm.xml")
    mdm_reader = ConfigReader(context, parse_plist_dict, normalize=False)
    mdm_data = mdm_reader.read_config(mdm_path)

    raw_endpoint = _extract_override_endpoint(mdm_data)
    if raw_endpoint is not None:
        parsed = parse_host_port(raw_endpoint)
        # Port 0 in override_warp_endpoint tells WARP to keep its default port.
        if parsed is not None and parsed[1] > 0:
            mod.udpPort = parsed[1]

    # Upstream services.cloudflare-warp.openFirewall defaults to true, opening udpPort.
    mod.claim(
        PortClaim("udp", mod.udpPort if mod.udpPort is not None else DEFAULT_UDP_PORT)
    )

    return mod
