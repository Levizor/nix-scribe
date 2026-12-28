"""SANE scanner hardware scanner.

Reads saned units (saned.socket, saned.service), the scanimage/airscan-discover
binaries, and /etc/sane.d/{dll.conf,net.conf,airscan.conf,dll.d/airscan}.
Across Ubuntu (libsane-common/sane-utils), Fedora (sane-backends/
sane-backends-daemon), and Arch (sane), dll.conf and net.conf share the same
/etc/sane.d/ layout, while Fedora ships sane-airscan without /etc/sane.d/
files (only /usr/bin/airscan-discover).

Commented entries in dll.conf are intentionally not mapped to
disabledDefaultBackends: distros comment out several backends by default, and
NixOS asserts at build time that every listed backend exists in sane-backends.
"""

from nix_scribe.export import nix_raw, nix_with_expr
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.text import parse_lines
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.hardware.sane import Sane

sane = Scanner("hardware.sane", phase=ScannerPhase.NORMAL)

SANED_UNITS = ("saned.socket", "saned.service")
SCANIMAGE_BIN = "scanimage"
AIRSCAN_BIN = "airscan-discover"
DLL_CONF_PATH = "/etc/sane.d/dll.conf"
NET_CONF_PATH = "/etc/sane.d/net.conf"
AIRSCAN_CONF_PATH = "/etc/sane.d/airscan.conf"
AIRSCAN_DLL_PATH = "/etc/sane.d/dll.d/airscan"
SANE_AIRSCAN_ATTR = "sane-airscan"


@sane.scanner()
def scan(context: SystemContext) -> Sane | None:
    saned_enabled = any(context.systemctl.is_enabled(unit) for unit in SANED_UNITS)
    has_scanimage = context.find_executable_path(SCANIMAGE_BIN) is not None
    has_dll_conf = context.is_file(DLL_CONF_PATH)
    has_net_conf = context.is_file(NET_CONF_PATH)
    # Fedora's sane-airscan omits /etc/sane.d/airscan.conf and dll.d/airscan.
    has_airscan = (
        context.find_executable_path(AIRSCAN_BIN) is not None
        or context.is_file(AIRSCAN_DLL_PATH)
        or context.is_file(AIRSCAN_CONF_PATH)
    )

    if not any((saned_enabled, has_scanimage, has_dll_conf, has_net_conf, has_airscan)):
        return None

    mod = Sane(enable=True)

    if has_airscan:
        mod.extraBackends = nix_with_expr("pkgs", [nix_raw(SANE_AIRSCAN_ATTR)])
        mod.claim(SANE_AIRSCAN_ATTR)

    if has_net_conf:
        reader = ConfigReader(context, lambda content: {"lines": parse_lines(content)})
        parsed = reader.read_config(NET_CONF_PATH)
        lines = parsed.get("lines")
        if lines:
            mod.netConf = "\n".join(lines)

    return mod
