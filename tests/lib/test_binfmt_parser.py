from nix_scribe.lib.parsers.binfmt import parse_binfmt


def test_parse_binfmt_standard_entries() -> None:
    content = """\
# AppImage binfmt registrations
; semicolon comment
:appimage_type_1:M:0:\\x7fELF....AI\\x01:\\xff\\xff\\xff\\xff\\x00\\x00\\x00\\x00\\xff\\xff\\xff:/usr/bin/appimage-run:
:appimage-type2:M:8:AI\\x02::/usr/bin/appimagelauncher:F
"""
    assert parse_binfmt(content) == {
        "appimage_type_1": {
            "type": "M",
            "offset": "0",
            "magic": r"\x7fELF....AI\x01",
            "mask": r"\xff\xff\xff\xff\x00\x00\x00\x00\xff\xff\xff",
            "interpreter": "/usr/bin/appimage-run",
            "flags": "",
        },
        "appimage-type2": {
            "type": "M",
            "offset": "8",
            "magic": r"AI\x02",
            "mask": "",
            "interpreter": "/usr/bin/appimagelauncher",
            "flags": "F",
        },
    }


def test_parse_binfmt_custom_delimiter_and_invalid_lines() -> None:
    content = """\
!custom!E!!customext!!/usr/bin/handler!
invalid line without enough delimiters
::M:0:abcd::/usr/bin/missing-name:
"""
    assert parse_binfmt(content) == {
        "custom": {
            "type": "E",
            "offset": "",
            "magic": "customext",
            "mask": "",
            "interpreter": "/usr/bin/handler",
            "flags": "",
        }
    }
