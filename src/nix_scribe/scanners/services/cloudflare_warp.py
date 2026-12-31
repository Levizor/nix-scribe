"""Scan Cloudflare WARP daemon configuration from ``warp-svc.service`` and ``mdm.xml``.

Reads systemd unit overrides/drop-ins for ``WorkingDirectory=`` (mapped to ``rootDir``)
and ``<rootDir>/mdm.xml`` for ``override_warp_endpoint`` (mapped to ``udpPort``).
Runtime state files (``settings.json``, ``conf.json``) are ignored to avoid pinning
daemon-managed edge endpoints. Reconciles ``openFirewall`` (default ``true``) and
``PortClaim("udp", port)`` against ``context.firewall``.
"""

import posixpath
from typing import Any

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.firewall import apply_open_firewall
from nix_scribe.lib.parsers.networking import parse_host_port
from nix_scribe.lib.parsers.plist import parse_plist_dict
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.cloudflare_warp import CloudflareWarp

cloudflare_warp = Scanner("services.cloudflare-warp", phase=ScannerPhase.NORMAL)

UNIT_NAME = "warp-svc.service"
DEFAULT_ROOT_DIR = "/var/lib/cloudflare-warp"
DEFAULT_UDP_PORT = 2408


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
def scan(
    context: SystemContext,
    diagnostics: Diagnostics | None = None,
) -> CloudflareWarp | None:
    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    mod = CloudflareWarp(enable=True)

    unit = context.systemctl.read_unit(UNIT_NAME)
    working_dir = unit.get("Service", "WorkingDirectory") if unit is not None else None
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
    udp_port = mod.udpPort if mod.udpPort is not None else DEFAULT_UDP_PORT
    apply_open_firewall(
        mod,
        context,
        (PortClaim("udp", udp_port),),
        diagnostics=diagnostics,
    )

    return mod
