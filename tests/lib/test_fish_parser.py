from nix_scribe.lib.parsers.fish import parse_fish_config


def test_parse_fish_config_empty_and_comments() -> None:
    assert parse_fish_config("") == {"aliases": {}, "abbrs": {}}
    assert parse_fish_config("# comment only\n   \n# another\n") == {
        "aliases": {},
        "abbrs": {},
    }


def test_parse_fish_config_aliases() -> None:
    content = """\
    # System aliases
    alias ll 'ls -la'
    alias la="ls -A"
    alias gs git status
    alias --save v nvim
    alias -s grep 'grep --color=auto'
    alias -- l 'ls -CF'
    alias c='clear' # inline comment
    alias broken
    alias empty=
    alias -x nope value
    """
    result = parse_fish_config(content)
    assert result["aliases"] == {
        "ll": "ls -la",
        "la": "ls -A",
        "gs": "git status",
        "v": "nvim",
        "grep": "grep --color=auto",
        "l": "ls -CF",
        "c": "clear",
    }
    assert result["abbrs"] == {}


def test_parse_fish_config_abbrs() -> None:
    content = """\
    abbr -a gco git checkout
    abbr --add gp "git push"
    abbr -a -- npu 'nix-prefetch-url'
    abbr -g --add gs git status
    abbr -U g git
    abbr gd git diff
    abbr -a --position anywhere foo bar
    abbr -a --regex '.*' --function bar baz
    abbr -a --set-cursor gcm 'git commit -m "%"'
    abbr -e gco
    abbr --erase gp
    abbr -l
    abbr -a onlyname
    abbr -a bad=name value
    """
    result = parse_fish_config(content)
    assert result["abbrs"] == {
        "gco": "git checkout",
        "gp": "git push",
        "npu": "nix-prefetch-url",
        "gs": "git status",
        "g": "git",
        "gd": "git diff",
    }
    assert result["aliases"] == {}


def test_parse_fish_config_skips_blocks_and_boilerplate() -> None:
    content = """\
    set -gx EDITOR nvim
    status is-login; and exit
    if status is-interactive
        alias inside_if 'echo nope'
        abbr -a inside_abbr nope
        if test -f /etc/extra
            echo end
        else
            alias inside_else 'echo nope'
        end
    end
    function my_helper
        alias inside_fn 'echo nope'
        echo end
    end
    for x in a b
        alias inside_for 'echo nope'
    end
    if test -d /opt; alias single_line 'echo nope'; end
    alias top_level 'echo yes'
    abbr -a tl 'top level'
    set broken "unclosed quote
    """
    result = parse_fish_config(content)
    assert result == {
        "aliases": {"top_level": "echo yes"},
        "abbrs": {"tl": "top level"},
    }
