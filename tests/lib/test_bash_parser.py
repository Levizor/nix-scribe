from nix_scribe.lib.parsers.bash import BashRcData, parse_bashrc, strip_shell_comment


def test_strip_shell_comment() -> None:
    assert strip_shell_comment("alias ll='ls -la' # list") == "alias ll='ls -la'"
    assert strip_shell_comment("echo foo#bar # trailing") == "echo foo#bar"
    assert strip_shell_comment("echo '# not a comment'") == "echo '# not a comment'"
    assert strip_shell_comment("# full comment") == ""


def test_parse_bashrc() -> None:
    content = """
# comment
alias ll='ls -la'
alias -- gs=git_status
source /usr/share/vte/vte-2.91.sh
. "/opt/ble.sh"
shopt -u progcomp
"""
    assert parse_bashrc(content) == BashRcData(
        aliases={"ll": "ls -la", "gs": "git_status"},
        sourced=("/usr/share/vte/vte-2.91.sh", "/opt/ble.sh"),
        completion_disabled=True,
    )
    assert parse_bashrc("shopt -s progcomp").completion_disabled is False
    assert parse_bashrc("echo hi").completion_disabled is None
