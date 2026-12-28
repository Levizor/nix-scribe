"""Format-pure parsers for DNF command lines, NEVRA strings, and libdnf5 nevras.toml."""

from __future__ import annotations

import re
import tomllib

from nix_scribe.lib.parsers.text import split_shell_tokens

PACKAGE_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9+._-]*$")
_ANACONDA_REPO_RE = re.compile(r"^[0-9a-f]{32}$")
_STOCK_FEDORA_REPOS = frozenset(
    {"fedora", "updates", "updates-testing", "fedora-cisco-openh264"}
)
_INSTALL_CMDS = frozenset({"install", "reinstall", "in"})
_REMOVE_CMDS = frozenset({"remove", "erase", "rm"})
_VALUE_FLAGS = frozenset({"-c", "--config", "--releasever", "--setopt"})
_RPM_ARCHES = frozenset({"x86_64", "noarch", "i686", "aarch64"})


def is_bootstrap_cmdline(cmdline: str) -> bool:
    """Returns True for installer/bootstrap DNF invocations (installroot, anaconda, kiwi)."""
    cmd_lower = cmdline.lower()
    return any(flag in cmd_lower for flag in ("--installroot", "anaconda", "kiwi"))


def parse_dnf_cmdline(cmdline: str) -> tuple[str | None, set[str]]:
    """Extracts ('install'|'remove'|None, package_names) from a DNF history command line."""
    tokens = split_shell_tokens(cmdline)
    subcommand: str | None = None
    target_tokens: list[str] = []

    for i, tok in enumerate(tokens):
        if tok in _INSTALL_CMDS:
            subcommand = "install"
            target_tokens = tokens[i + 1 :]
            break
        if tok in _REMOVE_CMDS:
            subcommand = "remove"
            target_tokens = tokens[i + 1 :]
            break

    packages: set[str] = set()
    if not subcommand:
        return subcommand, packages

    skip_next = False
    for tok in target_tokens:
        if skip_next:
            skip_next = False
            continue
        if tok.startswith("-"):
            if tok in _VALUE_FLAGS:
                skip_next = True
            continue
        parts = tok.rsplit(".", 1)
        clean_tok = parts[0] if len(parts) == 2 and parts[1] in _RPM_ARCHES else tok
        if PACKAGE_NAME_PATTERN.match(clean_tok):
            packages.add(clean_tok)
        elif PACKAGE_NAME_PATTERN.match(tok):
            packages.add(tok)

    return subcommand, packages


def normalize_dnf_repo(from_repo: str, distro_repo: str) -> str:
    """Maps stock Fedora repos and Anaconda hashes to distro_repo, keeping third-party IDs."""
    if not from_repo or from_repo in _STOCK_FEDORA_REPOS:
        return distro_repo
    if _ANACONDA_REPO_RE.match(from_repo):
        return distro_repo
    return from_repo


def nevra_to_name(nevra: str) -> str | None:
    """Extracts the package name from an RPM NEVRA string (name-version-release.arch)."""
    parts = nevra.rsplit("-", 2)
    if len(parts) != 3 or not parts[0]:
        return None
    return parts[0]


def parse_dnf5_nevras(content: str) -> dict[str, str]:
    """Parses libdnf5 nevras.toml into a mapping of package name to from_repo."""
    data = tomllib.loads(content)
    nevras = data.get("nevras")
    if not isinstance(nevras, dict):
        return {}
    result: dict[str, str] = {}
    for nevra, meta in nevras.items():
        if not isinstance(meta, dict):
            continue
        from_repo = meta.get("from_repo")
        if not isinstance(from_repo, str) or not from_repo:
            continue
        name = nevra_to_name(nevra)
        if name:
            result[name] = from_repo
    return result
