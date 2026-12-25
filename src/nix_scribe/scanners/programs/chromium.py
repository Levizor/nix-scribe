"""Scanner for NixOS ``programs.chromium`` policies and preferences.

Reads ``/etc/chromium/policies/{managed,recommended}/*.json``,
``/etc/chromium/initial_preferences``, and Plasma browser integration native
messaging host manifests. In NixOS, ``programs.chromium.enable`` only emits
policy/preference files (for Chromium, Chrome, and Brave) and does not install
the browser package itself, so this scanner neither claims ``chromium`` nor
emits a no-op ``enable = true`` when only the browser binary is present.

Fedora's ``/etc/chromium/master_preferences`` (legacy default) and
``/etc/chromium/chromium.conf`` (distro CLI flags) are intentionally skipped.
"""

from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.json import parse_json
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.chromium import Chromium

chromium = Scanner("programs.chromium")

MANAGED_POLICY_PATHS = ["/etc/chromium/policies/managed"]
RECOMMENDED_POLICY_PATHS = ["/etc/chromium/policies/recommended"]
INITIAL_PREFS_PATH = "/etc/chromium/initial_preferences"
PLASMA_HOST_PATHS = [
    "/etc/chromium/native-messaging-hosts/org.kde.plasma.browser_integration.json",
    "/etc/opt/chrome/native-messaging-hosts/org.kde.plasma.browser_integration.json",
]


def _apply_managed_policies(mod: Chromium, managed: dict[str, Any]) -> None:
    extra: dict[str, Any] = {}
    for key, value in managed.items():
        if key == "HomepageLocation" and isinstance(value, str):
            mod.homepageLocation = value
        elif key == "DefaultSearchProviderEnabled" and isinstance(value, bool):
            mod.defaultSearchProviderEnabled = value
        elif key == "DefaultSearchProviderSearchURL" and isinstance(value, str):
            mod.defaultSearchProviderSearchURL = value
        elif key == "DefaultSearchProviderSuggestURL" and isinstance(value, str):
            mod.defaultSearchProviderSuggestURL = value
        elif (
            key == "ExtensionInstallForcelist"
            and isinstance(value, list)
            and all(isinstance(item, str) for item in value)
        ):
            mod.extensions = value
        else:
            extra[key] = value

    if extra:
        mod.extraOpts = extra


@chromium.scanner()
def scan(context: SystemContext) -> Chromium | None:
    reader = ConfigReader(context, parse_json, normalize=False, suffix=".json")
    managed = reader.read_merge_configs_from_paths_list(MANAGED_POLICY_PATHS)
    recommended = reader.read_merge_configs_from_paths_list(RECOMMENDED_POLICY_PATHS)

    initial_prefs: dict[str, Any] = {}
    if context.is_file(INITIAL_PREFS_PATH):
        prefs_reader = ConfigReader(context, parse_json, normalize=False)
        initial_prefs = prefs_reader.read_config(INITIAL_PREFS_PATH)

    plasma_integration = any(context.path_exists(p) for p in PLASMA_HOST_PATHS)

    if not managed and not recommended and not initial_prefs and not plasma_integration:
        return None

    mod = Chromium(enable=True)
    if managed:
        _apply_managed_policies(mod, managed)
    if recommended:
        mod.extraOptsRecommended = recommended
    if initial_prefs:
        mod.initialPrefs = initial_prefs
    if plasma_integration:
        mod.enablePlasmaBrowserIntegration = True

    return mod
