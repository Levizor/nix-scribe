from nix_scribe.lib.nix_module import NixModule, option


class EnvironmentVariables(NixModule, prefix="environment"):
    """System-wide environment variables."""

    variables: dict[str, str] = option()
