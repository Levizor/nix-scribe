"""Emits baseline NixOS settings not derived from the source system.

Provides system.stateVersion, nix.settings.experimental-features, and a
commented-out nixpkgs.config.allowUnfree hint in a single module across all
modularization levels. Enabled by default; opt out with `-d nix.defaults`.
"""

from nix_scribe.export import nix_annotated
from nix_scribe.lib.scanner import Scanner
from nix_scribe.modules.nixos.nix.defaults import NixDefaults

# Update when the latest stable NixOS release advances.
LATEST_STATE_VERSION = "26.11"

STATE_VERSION_COMMENT = (
    "Set to the NixOS release you originally installed. "
    "Do not bump this blindly on an existing system.\n"
    "Read more: https://search.nixos.org/options?query=system.stateVersion&type=options#show=option%253Asystem.stateVersion"
)
EXPERIMENTAL_FEATURES_COMMENT = r"Still experimental btw ¯\_(ツ)_/¯"
ALLOW_UNFREE_COMMENT = (
    "Uncomment if evaluation fails due to unfree packages "
    "(e.g. android-studio, steam, vscode)."
)

defaults = Scanner("nix.defaults", default_enabled=True)


@defaults.scanner()
def scan() -> NixDefaults:
    return NixDefaults(
        state_version=nix_annotated(LATEST_STATE_VERSION, STATE_VERSION_COMMENT),
        experimental_features=nix_annotated(
            ["nix-command", "flakes"],
            EXPERIMENTAL_FEATURES_COMMENT,
        ),
        nixpkgs_config=nix_annotated(
            {"allowUnfree": True},
            ALLOW_UNFREE_COMMENT,
            commented=True,
        ),
    )
