"""Scan GnuPG agent configuration, sockets, and pinentry across distros.

Reads `/etc/gnupg/gpg-agent.conf`, `gpg-agent` binary presence, and systemd
user socket units (`gpg-agent.{service,socket}`, `gpg-agent-browser.socket`,
`gpg-agent-extra.socket`, `gpg-agent-ssh.socket`). Arch ships vendor sockets
under `/usr/lib/systemd/user/`, while Ubuntu/Fedora split `gpg-agent` out from
`gnupg`. Yields when `gpg-agent.{service,socket}` is masked. Bare flags in
`gpg-agent.conf` are emitted as `""` because NixOS `pkgs.formats.keyValue`
renders booleans as `true`/`false`.
"""

from __future__ import annotations

import posixpath
from functools import partial
from typing import Any

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_space_kv
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.programs.gnupg.agent import GnupgAgent

gnupg_agent = Scanner("programs.gnupg.agent", phase=ScannerPhase.NORMAL)

GPG_AGENT_CONFIG_PATH = "/etc/gnupg/gpg-agent.conf"
GPG_AGENT_BINARY = "gpg-agent"
GPG_AGENT_USER_UNITS = (
    "gpg-agent.service",
    "gpg-agent.socket",
)
GPG_AGENT_BROWSER_SOCKET = "gpg-agent-browser.socket"
GPG_AGENT_EXTRA_SOCKET = "gpg-agent-extra.socket"
GPG_AGENT_SSH_SOCKET = "gpg-agent-ssh.socket"

PINENTRY_BIN_MAP: dict[str, str] = {
    "pinentry-all": "pinentry-all",
    "pinentry-bemenu": "pinentry-bemenu",
    "pinentry-curses": "pinentry-curses",
    "pinentry-dmenu": "pinentry-dmenu",
    "pinentry-egui": "pinentry-egui",
    "pinentry-emacs": "pinentry-emacs",
    "pinentry-gnome3": "pinentry-gnome3",
    "pinentry-gtk-2": "pinentry-gtk2",
    "pinentry-gtk2": "pinentry-gtk2",
    "pinentry-qt": "pinentry-qt",
    "pinentry-qt5": "pinentry-qt",
    "pinentry-qt6": "pinentry-qt",
    "pinentry-rofi": "pinentry-rofi",
    "pinentry-tty": "pinentry-tty",
}

PINENTRY_FALLBACK_BINARIES: tuple[str, ...] = (
    "pinentry-gnome3",
    "pinentry-qt",
    "pinentry-qt6",
    "pinentry-qt5",
    "pinentry-gtk-2",
    "pinentry-gtk2",
    "pinentry-emacs",
    "pinentry-bemenu",
    "pinentry-rofi",
    "pinentry-dmenu",
    "pinentry-egui",
    "pinentry-curses",
    "pinentry-tty",
    "pinentry-all",
)

HANDLED_SETTINGS = frozenset({"enable-ssh-support", "pinentry-program"})


def _resolve_pinentry_attr(context: SystemContext, path: str) -> str | None:
    basename = posixpath.basename(path)
    if basename in PINENTRY_BIN_MAP:
        return PINENTRY_BIN_MAP[basename]

    # Follow symlink chains so `/usr/bin/pinentry` -> `/etc/alternatives/pinentry` resolves.
    target = context.readlink(path, recursive=True)
    if target is not None:
        return PINENTRY_BIN_MAP.get(posixpath.basename(target))

    return None


def _detect_pinentry_package(context: SystemContext) -> str | None:
    default_bin = context.find_executable_path("pinentry")
    if default_bin is not None:
        attr = _resolve_pinentry_attr(context, default_bin)
        if attr is not None:
            return attr

    for binary in PINENTRY_FALLBACK_BINARIES:
        if context.find_executable_path(binary) is not None:
            return PINENTRY_BIN_MAP[binary]

    return None


def _translate_settings(config: dict[str, str | None]) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    for key, raw_value in config.items():
        if key in HANDLED_SETTINGS:
            continue
        if raw_value is None:
            # NixOS keyValue format prints `true`/`false`, which gpg-agent rejects for flags.
            settings[key] = ""
            continue
        int_value = parse_int(raw_value)
        settings[key] = int_value if int_value is not None else raw_value
    return settings


@gnupg_agent.scanner()
def scan(context: SystemContext) -> GnupgAgent | None:
    user_systemctl = context.user_systemctl
    if any(user_systemctl.is_masked(u) for u in GPG_AGENT_USER_UNITS):
        return None

    has_config = context.path_exists(GPG_AGENT_CONFIG_PATH)
    has_binary = context.find_executable_path(GPG_AGENT_BINARY) is not None
    has_unit = any(user_systemctl.exists(u) for u in GPG_AGENT_USER_UNITS)
    if not (has_config or has_binary or has_unit):
        return None

    reader = ConfigReader(
        context,
        partial(parse_space_kv, allow_bare_keys=True, comment_prefixes=("#",)),
        normalize=False,
    )
    config: dict[str, str | None] = (
        reader.read_config(GPG_AGENT_CONFIG_PATH) if has_config else {}
    )

    mod = GnupgAgent(enable=True)
    mod.enableBrowserSocket = user_systemctl.is_enabled(GPG_AGENT_BROWSER_SOCKET)
    mod.enableExtraSocket = user_systemctl.is_enabled(GPG_AGENT_EXTRA_SOCKET)
    mod.enableSSHSupport = "enable-ssh-support" in config or user_systemctl.is_enabled(
        GPG_AGENT_SSH_SOCKET
    )

    pinentry_attr: str | None = None
    configured_pinentry = config.get("pinentry-program")
    if isinstance(configured_pinentry, str) and configured_pinentry:
        pinentry_attr = _resolve_pinentry_attr(context, configured_pinentry)
    if pinentry_attr is None:
        pinentry_attr = _detect_pinentry_package(context)

    if pinentry_attr is not None:
        mod.pinentryPackage = nix_raw(f"pkgs.{pinentry_attr}")
        mod.claim(pinentry_attr)

    settings = _translate_settings(config)
    if settings:
        mod.settings = settings

    return mod
