"""Scan scx_loader state from `scx_loader.service` and its TOML configuration.

Reads the first present config file in upstream precedence order:
`/etc/scx_loader/config.toml` then `/etc/scx_loader.toml` (Arch `scx-tools` ships
`scx_loader.service` without a default `/etc` file). NixOS `services.scx-loader`
replaces removed `services.scx` and asserts both kernel >= 6.12 and that
`config.default_sched` is empty/null or present in `schedsPackages`
(`pkgs.scx.rustscheds` by default).
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.scx_loader import ScxLoader

scx_loader = Scanner("services.scx-loader", phase=ScannerPhase.NORMAL)

SCX_LOADER_UNIT = "scx_loader.service"
SCX_LOADER_CONFIG_PATHS = [
    "/etc/scx_loader/config.toml",
    "/etc/scx_loader.toml",
]


@scx_loader.scanner()
def scan(context: SystemContext) -> ScxLoader | None:
    if not context.systemctl.is_enabled(SCX_LOADER_UNIT):
        return None

    mod = ScxLoader(enable=True)

    # Upstream scx_loader loads the first matching file rather than merging them.
    reader = ConfigReader(context, parse_toml, normalize=False)
    for path in SCX_LOADER_CONFIG_PATHS:
        if context.is_file(path):
            config: dict[str, Any] = reader.read_config(path)
            if config:
                mod.config = config
            break

    return mod
