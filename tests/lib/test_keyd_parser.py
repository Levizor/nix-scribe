from nix_scribe.lib.parsers.keyd import parse_keyd


def test_parse_keyd_empty_and_comments() -> None:
    assert parse_keyd("") == {"ids": [], "sections": {}, "compound_raw": ""}
    assert parse_keyd("# just a comment\n\n") == {
        "ids": [],
        "sections": {},
        "compound_raw": "",
    }


def test_parse_keyd_ids_sections_and_compound_layers() -> None:
    content = """\
[ids]
# match all keyboards except one
*
-0123:0456
1ea7:0907

[main]
capslock = overload(control, esc)
rightalt = layer(rightalt)

[rightalt]
h = left
j = down

[control+shift]
h = left
k = up

[alt+meta]
space = enter
"""
    parsed = parse_keyd(content)
    assert parsed["ids"] == ["*", "-0123:0456", "1ea7:0907"]
    assert parsed["sections"] == {
        "main": {
            "capslock": "overload(control, esc)",
            "rightalt": "layer(rightalt)",
        },
        "rightalt": {
            "h": "left",
            "j": "down",
        },
    }
    assert parsed["compound_raw"] == (
        "[control+shift]\nh = left\nk = up\n\n[alt+meta]\nspace = enter"
    )


def test_parse_keyd_preserves_case_and_drops_empty_sections() -> None:
    content = """\
[ids]
*

[empty]
# nothing here

[main]
C-a = S-b
"""
    parsed = parse_keyd(content)
    assert parsed["ids"] == ["*"]
    assert parsed["sections"] == {"main": {"C-a": "S-b"}}
    assert parsed["compound_raw"] == ""
