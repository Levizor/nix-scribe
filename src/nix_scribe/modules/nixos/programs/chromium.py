from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Chromium(NixModule, prefix="programs.chromium"):
    """Chromium policy and browser integration configuration.

    Intentionally declares no package claim because NixOS only manages
    policy/preference JSON files and native messaging hosts under /etc.
    """

    enable: bool = option(nix_default=False)
    enablePlasmaBrowserIntegration: bool = option(nix_default=False)
    extensions: list[str] = option()
    homepageLocation: str = option()
    defaultSearchProviderEnabled: bool = option()
    defaultSearchProviderSearchURL: str = option()
    defaultSearchProviderSuggestURL: str = option()
    extraOpts: dict[str, Any] = option()
    extraOptsRecommended: dict[str, Any] = option()
    initialPrefs: dict[str, Any] = option()
