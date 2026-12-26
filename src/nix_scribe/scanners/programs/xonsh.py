"""Scanner for ``programs.xonsh``.

Ubuntu, Fedora, and Arch packages install ``/usr/bin/xonsh`` with no default
``/etc`` files. Admins may place system-wide Python/xonsh startup code in
``/etc/xonsh/xonshrc`` (upstream path) or legacy ``/etc/xonshrc``.
``bashCompletion.enable`` is omitted because distros do not expose a xonsh-
specific toggle separate from installing ``bash-completion``.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.xonsh import Xonsh

xonsh = Scanner("programs.xonsh")

CONFIG_PATHS = ["/etc/xonsh/xonshrc", "/etc/xonshrc"]


def _extract_custom_config(text: str) -> str:
    # Preserve leading indentation because xonshrc uses Python block syntax.
    lines = [
        line.rstrip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return "\n".join(lines)


@xonsh.scanner()
def scan(context: SystemContext) -> Xonsh | None:
    has_bin = context.find_executable_path("xonsh") is not None
    config_text = None
    for path in CONFIG_PATHS:
        if context.path_exists(path):
            config_text = context.read_file(path)
            break

    if not has_bin and config_text is None:
        return None

    mod = Xonsh(enable=True)
    if config_text is not None:
        custom = _extract_custom_config(config_text)
        if custom:
            mod.config = custom

    return mod
