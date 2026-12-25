from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class ScxLoader(
    NixModule,
    prefix="services.scx-loader",
    claims={"scx-loader", "scx.rustscheds"},
):
    """services.scx-loader configuration."""

    enable: bool = option(nix_default=False)
    config: dict[str, Any] = option()
