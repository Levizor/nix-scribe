from nix_scribe.lib.parsers.tmux import TmuxDirective, parse_tmux_conf


def test_parse_tmux_conf_skips_comments_and_blanks() -> None:
    text = """\
    # Full line comment

       # Indented comment
    """
    assert parse_tmux_conf(text) == []


def test_parse_tmux_conf_directives_and_flags() -> None:
    text = """\
    set -g base-index 1
    set-option -s escape-time 0
    setw -g aggressive-resize on
    set -g default-terminal "tmux-256color"
    set -g @plugin 'tmux-plugins/tmux-sensible'
    set -g status-right "#{host}"
    new-session -A -s 0
    """
    assert parse_tmux_conf(text) == [
        TmuxDirective(
            command="set",
            flags=("-g",),
            args=("base-index", "1"),
            raw="set -g base-index 1",
        ),
        TmuxDirective(
            command="set-option",
            flags=("-s",),
            args=("escape-time", "0"),
            raw="set-option -s escape-time 0",
        ),
        TmuxDirective(
            command="setw",
            flags=("-g",),
            args=("aggressive-resize", "on"),
            raw="setw -g aggressive-resize on",
        ),
        TmuxDirective(
            command="set",
            flags=("-g",),
            args=("default-terminal", "tmux-256color"),
            raw='set -g default-terminal "tmux-256color"',
        ),
        TmuxDirective(
            command="set",
            flags=("-g",),
            args=("@plugin", "tmux-plugins/tmux-sensible"),
            raw="set -g @plugin 'tmux-plugins/tmux-sensible'",
        ),
        TmuxDirective(
            command="set",
            flags=("-g",),
            args=("status-right", "#{host}"),
            raw='set -g status-right "#{host}"',
        ),
        TmuxDirective(
            command="new-session",
            flags=("-A", "-s"),
            args=("0",),
            raw="new-session -A -s 0",
        ),
    ]


def test_parse_tmux_conf_compound_and_unbalanced_quotes() -> None:
    text = """\
    bind r source-file ~/.tmux.conf \\; display "reloaded"
    set -g status-left "unterminated
    """
    directives = parse_tmux_conf(text)
    assert len(directives) == 2
    assert directives[0].compound is True
    assert directives[0].raw == 'bind r source-file ~/.tmux.conf \\; display "reloaded"'
    assert directives[1].compound is True
    assert directives[1].raw == 'set -g status-left "unterminated'


def test_parse_tmux_conf_negative_int_not_treated_as_flag() -> None:
    directives = parse_tmux_conf("set -g some-opt -1")
    assert directives == [
        TmuxDirective(
            command="set",
            flags=("-g",),
            args=("some-opt", "-1"),
            raw="set -g some-opt -1",
        )
    ]
