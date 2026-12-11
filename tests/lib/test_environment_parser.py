from nix_scribe.lib.parsers.environment import parse_environment


def test_parse_environment_basic_and_quotes() -> None:
    content = """\
# System environment
; Semicolon comment
EDITOR=nvim
VISUAL="code --wait"
SINGLE='literal \\"value\\"'
ESCAPED="hello \\"world\\" \\\\ path"
EMPTY=
EMPTY_QUOTED=""
"""
    assert parse_environment(content) == {
        "EDITOR": "nvim",
        "VISUAL": "code --wait",
        "SINGLE": 'literal \\"value\\"',
        "ESCAPED": 'hello "world" \\ path',
        "EMPTY": "",
        "EMPTY_QUOTED": "",
    }


def test_parse_environment_export_prefix_and_duplicates() -> None:
    content = """\
export EDITOR=vim
export   PAGER="bat"
EDITOR=nvim
"""
    assert parse_environment(content) == {
        "EDITOR": "nvim",
        "PAGER": "bat",
    }


def test_parse_environment_line_continuations() -> None:
    content = """\
FREETYPE_PROPERTIES=truetype:interpreter-version=40 \\
cff:no-stem-darkening=0
ESCAPED_BS="ends-with-backslash\\\\"
"""
    assert parse_environment(content) == {
        "FREETYPE_PROPERTIES": "truetype:interpreter-version=40 cff:no-stem-darkening=0",
        "ESCAPED_BS": "ends-with-backslash\\",
    }


def test_parse_environment_preserves_string_literals_and_expansions() -> None:
    content = """\
FLAG_TRUE=true
FLAG_FALSE=false
VERSION=1.5
PADDED=01
URL=https://example.com?a=1&b=2
CARGO_HOME=$HOME/.cargo
XDG_CONFIG_HOME=${HOME}/.config
FALLBACK=${FOO:-bar}
"""
    assert parse_environment(content) == {
        "FLAG_TRUE": "true",
        "FLAG_FALSE": "false",
        "VERSION": "1.5",
        "PADDED": "01",
        "URL": "https://example.com?a=1&b=2",
        "CARGO_HOME": "$HOME/.cargo",
        "XDG_CONFIG_HOME": "${HOME}/.config",
        "FALLBACK": "${FOO:-bar}",
    }


def test_parse_environment_skips_invalid_lines() -> None:
    content = """\
NOT_AN_ASSIGNMENT
123_BAD=value
BAD-KEY=value
BAD.KEY=value
=missing_key
GOOD_KEY_1=ok
_LEADING_UNDERSCORE=ok
"""
    assert parse_environment(content) == {
        "GOOD_KEY_1": "ok",
        "_LEADING_UNDERSCORE": "ok",
    }
