import tomllib

import pytest

from nix_scribe.lib.parsers.toml import parse_toml


def test_parse_toml_valid_document() -> None:
    content = """\
    [terminal]
    vt = 1
    switch = false

    [default_session]
    command = "tuigreet --time --cmd sway"
    user = "greeter"

    [commands]
    reboot = ["systemctl", "reboot"]
    """
    assert parse_toml(content) == {
        "terminal": {"vt": 1, "switch": False},
        "default_session": {
            "command": "tuigreet --time --cmd sway",
            "user": "greeter",
        },
        "commands": {"reboot": ["systemctl", "reboot"]},
    }


def test_parse_toml_empty_or_whitespace() -> None:
    assert parse_toml("") == {}
    assert parse_toml("   \n\t  ") == {}


def test_parse_toml_comments_only() -> None:
    assert parse_toml("# comment only\n") == {}


def test_parse_toml_malformed_raises() -> None:
    with pytest.raises(tomllib.TOMLDecodeError):
        parse_toml("[broken\nkey = ")
