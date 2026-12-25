from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Ananicy(
    NixModule,
    prefix="services.ananicy",
    claims={"ananicy-cpp"},
):
    """Ananicy auto-nice daemon configuration."""

    enable: bool = option(nix_default=False)
    package: Any = option(arguments={"pkgs"})
    rulesProvider: Any = option(
        arguments={"pkgs"},
        claims={"ananicy-rules-cachyos"},
    )
    settings: dict[str, Any] = option()
