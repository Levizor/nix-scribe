"""Scan for tmux installation and system-wide /etc/tmux.conf configuration.

Ubuntu, Fedora, and Arch ship /usr/bin/tmux with no default /etc/tmux.conf;
Fedora additionally installs a template tmux@.service and adds tmux to
/etc/shells. Recognized options and verified pkgs.tmuxPlugins entries are mapped
to structured programs.tmux options, and remaining active lines are preserved
in programs.tmux.extraConfig.
"""

from pathlib import PurePosixPath

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.scalars import parse_bool, parse_int
from nix_scribe.lib.parsers.tmux import TmuxDirective, parse_tmux_conf
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.tmux import Tmux

TMUX_CONF_PATH = "/etc/tmux.conf"

SET_COMMANDS = frozenset({"set", "set-option", "setw", "set-window-option"})
RUN_COMMANDS = frozenset({"run", "run-shell"})
NEW_SESSION_COMMANDS = frozenset({"new", "new-session"})
UNSUPPORTED_SET_FLAGS = frozenset({"a", "u", "o", "F"})
VALID_KEY_MODES = frozenset({"emacs", "vi"})

# Verified derivations under pkgs.tmuxPlugins in nixpkgs.
KNOWN_TMUX_PLUGINS: frozenset[str] = frozenset(
    {
        "battery",
        "better-mouse-mode",
        "catppuccin",
        "continuum",
        "copy-toolkit",
        "copycat",
        "cpu",
        "ctrlw",
        "dotbar",
        "dracula",
        "extrakto",
        "fingers",
        "fpp",
        "fuzzback",
        "fzf-tmux-url",
        "gruvbox",
        "harpoon",
        "jump",
        "lazy-restore",
        "logging",
        "maildir-counter",
        "minimal-tmux-status",
        "mode-indicator",
        "net-speed",
        "nord",
        "onedark-theme",
        "online-status",
        "open",
        "pain-control",
        "pass",
        "plumb",
        "power-theme",
        "prefix-highlight",
        "resurrect",
        "rose-pine",
        "search-panes",
        "sensible",
        "session-wizard",
        "sessionist",
        "sidebar",
        "sysstat",
        "t-smart-tmux-session-manager",
        "tilish",
        "tmux-colors-solarized",
        "tmux-floax",
        "tmux-fzf",
        "tmux-nova",
        "tmux-powerline",
        "tmux-session-manager",
        "tmux-sessionx",
        "tmux-sm",
        "tmux-thumbs",
        "tmux-toggle-popup",
        "tmux-tpad",
        "tmux-which-key",
        "tmux-window-name",
        "tokyo-night-tmux",
        "ukiyo",
        "urlview",
        "vim-tmux-focus-events",
        "vim-tmux-navigator",
        "weather",
        "yank",
    }
)

# Common TPM owner/repo slugs whose repo name alone is ambiguous (e.g. "tmux").
TPM_OWNER_REPO_ALIASES: dict[str, str] = {
    "arcticicestudio/nord-tmux": "nord",
    "catppuccin/tmux": "catppuccin",
    "dracula/tmux": "dracula",
    "nordtheme/tmux": "nord",
    "rose-pine/tmux": "rose-pine",
}

tmux = Scanner("programs.tmux")


def _flag_chars(flags: tuple[str, ...]) -> set[str]:
    chars: set[str] = set()
    for flag in flags:
        if flag.startswith("-") and not flag.startswith("--"):
            chars.update(flag[1:])
    return chars


def _resolve_plugin_name(raw_name: str) -> str | None:
    cleaned = raw_name.strip().split("#", 1)[0].lower()
    if not cleaned:
        return None
    if cleaned in TPM_OWNER_REPO_ALIASES:
        return TPM_OWNER_REPO_ALIASES[cleaned]

    candidate = cleaned.rsplit("/", 1)[-1]
    if candidate in KNOWN_TMUX_PLUGINS:
        return candidate

    stripped = candidate.removeprefix("tmux-")
    if stripped in KNOWN_TMUX_PLUGINS:
        return stripped
    return None


def _resolve_run_shell_plugin(path_str: str) -> str | None:
    path = PurePosixPath(path_str)
    for candidate in (path.parent.name, path.stem):
        resolved = _resolve_plugin_name(candidate)
        if resolved is not None:
            return resolved
    return None


def _apply_set_option(directive: TmuxDirective, mod: Tmux, plugins: set[str]) -> bool:
    if len(directive.args) != 2:
        return False
    if _flag_chars(directive.flags) & UNSUPPORTED_SET_FLAGS:
        return False

    name, value = directive.args
    if name in ("base-index", "pane-base-index"):
        parsed = parse_int(value, minimum=0)
        if parsed is None:
            return False
        mod.baseIndex = parsed
        return True
    if name == "escape-time":
        parsed = parse_int(value, minimum=0)
        if parsed is None:
            return False
        mod.escapeTime = parsed
        return True
    if name == "history-limit":
        parsed = parse_int(value, minimum=0)
        if parsed is None:
            return False
        mod.historyLimit = parsed
        return True
    if name in ("mode-keys", "status-keys"):
        if value not in VALID_KEY_MODES:
            return False
        mod.keyMode = value
        return True
    if name == "default-terminal":
        mod.terminal = value
        return True
    if name == "prefix":
        if value.startswith("C-") and len(value) > 2:
            mod.shortcut = value[2:]
            return True
        return False
    if name == "clock-mode-style":
        if value in ("12", "24"):
            mod.clock24 = value == "24"
            return True
        return False
    if name == "aggressive-resize":
        parsed_bool = parse_bool(value)
        if parsed_bool is None:
            return False
        mod.aggressiveResize = parsed_bool
        return True
    if name == "@plugin":
        plugin = _resolve_plugin_name(value)
        if plugin is None:
            return False
        plugins.add(plugin)
        return True
    return False


def _apply_directive(directive: TmuxDirective, mod: Tmux, plugins: set[str]) -> bool:
    if directive.compound:
        return False

    if directive.command in SET_COMMANDS:
        return _apply_set_option(directive, mod, plugins)

    if directive.command in RUN_COMMANDS and len(directive.args) == 1:
        plugin = _resolve_run_shell_plugin(directive.args[0])
        if plugin is None:
            return False
        plugins.add(plugin)
        return True

    # NixOS programs.tmux.newSession emits exactly `new-session -A -s 0`.
    if (
        directive.command in NEW_SESSION_COMMANDS
        and directive.flags == ("-A", "-s")
        and directive.args == ("0",)
    ):
        mod.newSession = True
        return True

    return False


@tmux.scanner()
def scan(context: SystemContext) -> Tmux | None:
    if not context.find_executable_path("tmux"):
        return None

    mod = Tmux(enable=True)
    if not context.is_file(TMUX_CONF_PATH):
        return mod

    content = context.read_file(TMUX_CONF_PATH)
    if content is None:
        return mod

    plugins: set[str] = set()
    extra_lines: list[str] = []
    for directive in parse_tmux_conf(content):
        if not _apply_directive(directive, mod, plugins):
            extra_lines.append(directive.raw)

    if plugins:
        sorted_plugins = sorted(plugins)
        mod.plugins = nix_with_expr(
            "pkgs.tmuxPlugins", [nix_raw(attr) for attr in sorted_plugins]
        )
        mod.claim(*(f"tmuxPlugins.{attr}" for attr in sorted_plugins))

    if extra_lines:
        mod.extraConfig = "\n".join(extra_lines)

    return mod
