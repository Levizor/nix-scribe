"""Firefox scanner.

Detects the `firefox` executable (`/usr/bin/firefox` across Ubuntu, Fedora,
and Arch) and reads enterprise policies from `/etc/firefox/policies/policies.json`.
NixOS auto-sets `DisableAppUpdate = true` inside `programs.firefox.policies`
and wraps the attribute set in a top-level `policies` JSON key.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.json import parse_json
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.firefox import Firefox

firefox = Scanner("programs.firefox")

POLICIES_PATH = "/etc/firefox/policies/policies.json"


@firefox.scanner()
def scan(context: SystemContext) -> Firefox | None:
    if not context.find_executable_path("firefox"):
        return None

    mod = Firefox(enable=True)

    if context.is_file(POLICIES_PATH):
        reader = ConfigReader(context, parse_json)
        raw = reader.read_config(POLICIES_PATH)
        # NixOS wraps cfg.policies in { inherit (cfg) policies; }.
        policies = raw.get("policies") if isinstance(raw, dict) else None
        if isinstance(policies, dict) and policies:
            mod.policies = policies

    return mod
