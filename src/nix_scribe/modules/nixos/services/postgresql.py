from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Postgresql(
    NixModule,
    prefix="services.postgresql",
    claims={"postgresql"},
):
    """PostgreSQL relational database server configuration."""

    enable: bool = option(nix_default=False)
    enableTCPIP: bool = option(nix_default=False)
    enableJIT: bool = option(nix_default=False)
    extensions: Any = option()
    authentication: str = option(nix_default="")
    identMap: str = option(nix_default="")
    settings: dict[str, Any] = option(
        nix_default={
            "log_line_prefix": "[%p] ",
            "port": 5432,
        }
    )
