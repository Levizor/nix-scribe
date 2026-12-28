"""Scan `/etc/shells` for permissible login shells not managed by `programs.*`.

Reads `/etc/shells` (and `/etc/passwd` to check whether `dash` is actually an
assigned login shell) on Ubuntu, Fedora, and Arch. Runs in `ScannerPhase.LATE`
after `programs.{bash,zsh,fish}` so shells already registered by enabled NixOS
shell modules are not duplicated in `environment.shells`.
"""

from pathlib import PurePosixPath

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.lib.state import ScanState
from nix_scribe.modules.nixos.environment.shells import Shells
from nix_scribe.modules.nixos.programs.bash import Bash
from nix_scribe.modules.nixos.programs.fish import Fish
from nix_scribe.modules.nixos.programs.zsh import Zsh

shells = Scanner("environment.shells", phase=ScannerPhase.LATE)

SHELLS_PATH = "/etc/shells"
PASSWD_PATH = "/etc/passwd"

IGNORED_SHELLS = frozenset({"sh", "rbash", "nologin", "false", "git-shell"})

# Verified nixpkgs attributes satisfying lib.types.shellPackage.
SHELL_PACKAGES: dict[str, str] = {
    "bash": "bashInteractive",
    "zsh": "zsh",
    "fish": "fish",
    "xonsh": "xonsh",
    "nu": "nushell",
    "elvish": "elvish",
    "tcsh": "tcsh",
    "csh": "tcsh",
    "ksh": "ksh",
    "mksh": "mksh",
    "pwsh": "powershell",
    "dash": "dash",
}

PROGRAM_SHELL_MODULES: dict[str, type[NixModule]] = {
    "bash": Bash,
    "zsh": Zsh,
    "fish": Fish,
}


def _registered_program_shells(state: ScanState | None) -> set[str]:
    """Return shell basenames already registered by enabled `programs.*` modules."""
    if state is None:
        return set()

    registered: set[str] = set()
    for shell_name, mod_cls in PROGRAM_SHELL_MODULES.items():
        mod = state.get(mod_cls)
        if mod is not None and getattr(mod, "enable", False) is True:
            registered.add(shell_name)

    # programs.xonsh registers environment.shells in NixOS, though no contract exists here yet.
    for mod in state.results.values():
        if (
            mod is not None
            and mod.prefix == "programs.xonsh"
            and getattr(mod, "enable", False) is True
        ):
            registered.add("xonsh")

    return registered


def _passwd_shell_basenames(context: SystemContext) -> set[str]:
    """Return shell basenames assigned as login shells in `/etc/passwd`."""
    if not context.is_file(PASSWD_PATH):
        return set()
    content = context.read_file(PASSWD_PATH)
    if content is None:
        return set()

    assigned: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split(":")
        if len(fields) >= 7 and fields[6]:
            assigned.add(PurePosixPath(fields[6]).name)
    return assigned


def _parse_shells_entries(content: str) -> list[str]:
    """Extract absolute shell paths from `/etc/shells`, skipping comments and blanks."""
    entries: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or not line.startswith("/"):
            continue
        entries.append(line)
    return entries


@shells.scanner()
def scan(context: SystemContext, state: ScanState | None = None) -> Shells | None:
    if not context.is_file(SHELLS_PATH):
        return None
    content = context.read_file(SHELLS_PATH)
    if content is None:
        return None

    registered = _registered_program_shells(state)
    passwd_shells: set[str] | None = None
    seen_basenames: set[str] = set()
    seen_packages: set[str] = set()
    packages: list[str] = []

    for path in _parse_shells_entries(content):
        name = PurePosixPath(path).name
        if name in IGNORED_SHELLS or name in seen_basenames:
            continue

        attr = SHELL_PACKAGES.get(name)
        if attr is None or name in registered:
            continue

        if not context.path_exists(path):
            continue

        # Debian/Ubuntu list /bin/dash in /etc/shells solely for /bin/sh.
        if name == "dash":
            if passwd_shells is None:
                passwd_shells = _passwd_shell_basenames(context)
            if "dash" not in passwd_shells:
                continue

        seen_basenames.add(name)
        if attr not in seen_packages:
            seen_packages.add(attr)
            packages.append(attr)

    if not packages:
        return None

    mod = Shells(shells=nix_with_expr("pkgs", [nix_raw(attr) for attr in packages]))
    mod.claim(*packages)
    return mod
