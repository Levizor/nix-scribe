from nix_scribe.lib.nix_module import NixModule, option


class Ssh(NixModule, prefix="programs.ssh", claims={"openssh"}):
    """OpenSSH Client Configuration"""

    forwardX11: bool = option(nix_default=False)
    startAgent: bool = option(nix_default=False)
    extraConfig: str = option(nix_default="")
