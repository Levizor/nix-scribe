from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class ObsStudio(
    NixModule,
    prefix="programs.obs-studio",
    claims={"obs-studio"},
):
    """OBS Studio video recording and live streaming configuration."""

    enable: bool = option(nix_default=False)
    enableVirtualCamera: bool = option(nix_default=False)
    plugins: Any = option(arguments={"pkgs"})
