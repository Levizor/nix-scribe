from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.git import Git, GitLfs

git = Scanner("programs.git")

GITCONFIG_PATH = "/etc/gitconfig"


def _check_prompt_enabled(context: SystemContext) -> bool:
    for shell_init in ["/etc/bashrc", "/etc/bash.bashrc", "/etc/profile"]:
        if context.path_exists(shell_init):
            content = context.read_file(shell_init)
            if content is not None and (
                "__git_ps1" in content
                or "git-prompt.sh" in content
                or "git-sh-prompt" in content
            ):
                return True
    return False


@git.scanner()
def scan(context: SystemContext) -> Git | None:
    if not context.find_executable_path("git"):
        return None

    mod = Git(enable=True)

    if context.find_executable_path("git-lfs"):
        mod.lfs = GitLfs(enable=True)

    config = ConfigReader(context, parse_ini).read_config(GITCONFIG_PATH)
    if config:
        mod.config = config

    mod.prompt_enable = _check_prompt_enabled(context)

    return mod
