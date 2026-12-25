from nix_scribe.lib.parsers.zsh import parse_zsh_rc


def test_parse_aliases_quoted_unquoted_and_skip_flags():
    content = """\
# comment
alias ll='ls -la'
alias gs="git status"
alias -- la='ls -A'
alias c=clear
alias -g G='| grep'
alias -s txt=vim
alias bad=# not an alias
"""
    parsed = parse_zsh_rc(content)
    assert parsed.aliases == {
        "ll": "ls -la",
        "gs": "git status",
        "la": "ls -A",
        "c": "clear",
    }


def test_parse_sources():
    content = """\
# source /usr/share/oh-my-zsh/oh-my-zsh.sh
source /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
. "/usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh"
source $ZSH/oh-my-zsh.sh
"""
    parsed = parse_zsh_rc(content)
    assert parsed.sourced_paths == [
        "/usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh",
        "/usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh",
        "$ZSH/oh-my-zsh.sh",
    ]


def test_parse_history_and_completion():
    content = """\
export HISTSIZE=50000
SAVEHIST=50000
HISTFILE="$XDG_STATE_HOME/zsh/history"
autoload -Uz compinit && compinit
autoload -Uz bashcompinit && bashcompinit
"""
    parsed = parse_zsh_rc(content)
    assert parsed.hist_size == 50000
    assert parsed.save_hist == 50000
    assert parsed.hist_file == "$XDG_STATE_HOME/zsh/history"
    assert parsed.enable_compinit is True
    assert parsed.enable_bashcompinit is True


def test_parse_history_ignores_invalid_values():
    content = """\
HISTSIZE=0
SAVEHIST=-5
HISTSIZE=notanumber
HISTFILE=""
"""
    parsed = parse_zsh_rc(content)
    assert parsed.hist_size is None
    assert parsed.save_hist is None
    assert parsed.hist_file is None


def test_parse_oh_my_zsh_theme_and_multiline_plugins():
    content = """\
ZSH_THEME="robbyrussell"
plugins=(
  git # core plugin
  docker
  git
  kubectl
)
source "$ZSH/oh-my-zsh.sh"
"""
    parsed = parse_zsh_rc(content)
    assert parsed.oh_my_zsh_theme == "robbyrussell"
    assert parsed.oh_my_zsh_plugins == ["git", "docker", "kubectl"]
    assert parsed.sourced_paths == ["$ZSH/oh-my-zsh.sh"]


def test_parse_oh_my_zsh_single_line_plugins():
    content = "plugins=(git sudo z)\n"
    parsed = parse_zsh_rc(content)
    assert parsed.oh_my_zsh_plugins == ["git", "sudo", "z"]


def test_parse_setopt_normalized_and_deduplicated():
    content = """\
# setopt ignored_opt
setopt autocd extended_glob # navigation
setopt -- HIST_IGNORE_DUPS autocd
setopt -o share_history
unsetopt beep
"""
    parsed = parse_zsh_rc(content)
    assert parsed.set_options == [
        "AUTOCD",
        "EXTENDED_GLOB",
        "HIST_IGNORE_DUPS",
        "SHARE_HISTORY",
    ]
