from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class GitLfs(NixModule, claims={"git-lfs"}):
    enable: bool = option(nix_default=False)
    enablePureSSHTransfer: bool = option(nix_default=False)


class Git(NixModule, prefix="programs.git", claims={"git"}):
    """Git version control system"""

    enable: bool = option(nix_default=False)
    prompt_enable: bool = option("prompt.enable", nix_default=False)
    config: dict[str, Any] = option()
    lfs: GitLfs = option()
