import pytest

from nix_scribe.lib.parsers.xorg import (
    normalize_xorg_identifier,
    parse_xorg_bool,
    parse_xorg_conf,
    parse_xorg_dpi,
    parse_xorg_int,
    parse_xorg_number,
    parse_xorg_number_list,
    parse_xserverrc,
)


def test_normalize_xorg_identifier() -> None:
    assert normalize_xorg_identifier("XkbLayout") == "xkblayout"
    assert normalize_xorg_identifier("Dont_Zap") == "dontzap"
    assert normalize_xorg_identifier("SW cursor") == "swcursor"
    assert normalize_xorg_identifier("Match_Is_Keyboard") == "matchiskeyboard"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, True),
        ("1", True),
        ("on", True),
        ("TRUE", True),
        (" yes ", True),
        ("0", False),
        ("off", False),
        ("False", False),
        (" NO ", False),
        ("", None),
        ("maybe", None),
        ("2", None),
    ],
)
def test_parse_xorg_bool(raw: str | None, expected: bool | None) -> None:
    assert parse_xorg_bool(raw) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("24", 24),
        (" 250 ", 250),
        ("0", 0),
        ("-5", -5),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_xorg_int(raw: str | None, expected: int | None) -> None:
    assert parse_xorg_int(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", 0),
        ("2", 2),
        ("0.1", 0.1),
        (" -0.5 ", -0.5),
        ("nan", None),
        ("inf", None),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_xorg_number(raw: str | None, expected: int | float | None) -> None:
    assert parse_xorg_number(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.0 1.0 2.4 2.5", [0.0, 1.0, 2.4, 2.5]),
        ("0 1 2.5", [0, 1, 2.5]),
        ("  0.5  ", [0.5]),
        ("0.0 bad 1.0", None),
        ("0.0 nan", None),
        ("   ", None),
        (None, None),
    ],
)
def test_parse_xorg_number_list(
    raw: str | None, expected: list[int | float] | None
) -> None:
    assert parse_xorg_number_list(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("96 x 96", (96, 96)),
        ("144 X 144", (144, 144)),
        ("96 96", (96, 96)),
        ("96x96", (96, 96)),
        ("96", (96, 96)),
        ("96 x 120", (96, 120)),
        ("0 x 0", (0, 0)),
        ("auto", None),
        ("-96", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_xorg_dpi(raw: str | None, expected: tuple[int, int] | None) -> None:
    assert parse_xorg_dpi(raw) == expected


def test_parse_xorg_conf_keyboard_input_class() -> None:
    content = """\
# Written by systemd-localed(8)
Section "InputClass"
        Identifier "system-keyboard"
        MatchIsKeyboard "on"
        Option "XkbLayout" "de"
        Option "XkbModel" "pc105"
        Option "XkbVariant" "nodeadkeys"
        Option "XkbOptions" "grp:alt_shift_toggle"
EndSection
"""
    parsed = parse_xorg_conf(content)
    assert len(parsed["sections"]) == 1
    sec = parsed["sections"][0]
    assert sec["type"] == "InputClass"
    assert sec["entries"] == [
        {
            "keyword": "Identifier",
            "args": ["system-keyboard"],
            "raw": 'Identifier "system-keyboard"',
        },
        {
            "keyword": "MatchIsKeyboard",
            "args": ["on"],
            "raw": 'MatchIsKeyboard "on"',
        },
    ]
    assert sec["options"] == [
        {"name": "XkbLayout", "value": "de", "raw": 'Option "XkbLayout" "de"'},
        {"name": "XkbModel", "value": "pc105", "raw": 'Option "XkbModel" "pc105"'},
        {
            "name": "XkbVariant",
            "value": "nodeadkeys",
            "raw": 'Option "XkbVariant" "nodeadkeys"',
        },
        {
            "name": "XkbOptions",
            "value": "grp:alt_shift_toggle",
            "raw": 'Option "XkbOptions" "grp:alt_shift_toggle"',
        },
    ]
    assert sec["subsections"] == []


def test_parse_xorg_conf_subsection_and_bare_option() -> None:
    content = """\
Section "Screen"
    Identifier "Screen0"
    DefaultDepth 24
    Option "Stereo" # bare boolean flag option
    Option "XkbVariant" ""
    SubSection "Display"
        Depth 24
        Modes "1920x1080" "1280x720"
    EndSubSection
EndSection
"""
    parsed = parse_xorg_conf(content)
    assert len(parsed["sections"]) == 1
    sec = parsed["sections"][0]
    assert sec["type"] == "Screen"
    assert sec["entries"] == [
        {"keyword": "Identifier", "args": ["Screen0"], "raw": 'Identifier "Screen0"'},
        {"keyword": "DefaultDepth", "args": ["24"], "raw": "DefaultDepth 24"},
    ]
    assert sec["options"] == [
        {"name": "Stereo", "value": None, "raw": 'Option "Stereo"'},
        {"name": "XkbVariant", "value": "", "raw": 'Option "XkbVariant" ""'},
    ]
    assert len(sec["subsections"]) == 1
    sub = sec["subsections"][0]
    assert sub["type"] == "Display"
    assert sub["entries"] == [
        {"keyword": "Depth", "args": ["24"], "raw": "Depth 24"},
        {
            "keyword": "Modes",
            "args": ["1920x1080", "1280x720"],
            "raw": 'Modes "1920x1080" "1280x720"',
        },
    ]
    assert 'SubSection "Display"' in sec["raw_lines"]
    assert "EndSubSection" in sec["raw_lines"]


def test_parse_xorg_conf_case_underscore_and_escaped_quotes() -> None:
    content = r"""
SECTION "Server_Flags"
    option "Dont_Zap" "false"
    Option "CommentHash" "keep # inside quotes"
    Option "Quoted" "value with \"quotes\""
end_section
"""
    parsed = parse_xorg_conf(content)
    assert len(parsed["sections"]) == 1
    sec = parsed["sections"][0]
    assert sec["type"] == "Server_Flags"
    assert sec["options"] == [
        {"name": "Dont_Zap", "value": "false", "raw": 'option "Dont_Zap" "false"'},
        {
            "name": "CommentHash",
            "value": "keep # inside quotes",
            "raw": 'Option "CommentHash" "keep # inside quotes"',
        },
        {
            "name": "Quoted",
            "value": 'value with "quotes"',
            "raw": r'Option "Quoted" "value with \"quotes\""',
        },
    ]


def test_parse_xorg_conf_empty_and_comments_only() -> None:
    assert parse_xorg_conf("") == {"sections": []}
    assert parse_xorg_conf("# comment only\n   \n") == {"sections": []}


def test_parse_xserverrc_default_and_custom() -> None:
    default_script = """\
#!/bin/sh
exec /usr/bin/X -nolisten tcp "$@"
"""
    assert parse_xserverrc(default_script) == {
        "args": ["-nolisten", "tcp"],
        "listen_tcp": False,
    }

    custom_script = """\
#!/bin/sh
# Custom Xorg startup flags
exec /usr/bin/Xorg -dpi 144 -ardelay 250 -arinterval 25 -listen tcp "$@"
"""
    assert parse_xserverrc(custom_script) == {
        "args": [
            "-dpi",
            "144",
            "-ardelay",
            "250",
            "-arinterval",
            "25",
            "-listen",
            "tcp",
        ],
        "dpi": 144,
        "ardelay": 250,
        "arinterval": 25,
        "listen_tcp": True,
    }


def test_parse_xserverrc_flag_overrides_and_invalid_values() -> None:
    script = """\
#!/bin/sh
exec /usr/bin/X -dpi 0 -ardelay invalid -listen tcp -nolisten tcp -dpi 120 "$@"
"""
    assert parse_xserverrc(script) == {
        "args": [
            "-dpi",
            "0",
            "-ardelay",
            "invalid",
            "-listen",
            "tcp",
            "-nolisten",
            "tcp",
            "-dpi",
            "120",
        ],
        "dpi": 120,
        "listen_tcp": False,
    }


def test_parse_xserverrc_ignores_non_x_commands() -> None:
    script = """\
#!/bin/sh
export FOO=bar
echo "starting"
"""
    assert parse_xserverrc(script) == {"args": []}
