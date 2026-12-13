from nix_scribe.lib.parsers.tmpfiles import parse_tmpfiles

SAMPLE_TMPFILES = """\
# See tmpfiles.d(5) for details
q /tmp 1777 root root 10d
D! /var/tmp 1777 root root -
L /run/foo - - - - /usr/share/foo bar
R! /tmp/*
"""


def test_parse_tmpfiles_rules() -> None:
    result = parse_tmpfiles(SAMPLE_TMPFILES)
    rules = result["rules"]
    assert len(rules) == 4

    assert rules[0] == {
        "type": "q",
        "path": "/tmp",
        "mode": "1777",
        "user": "root",
        "group": "root",
        "age": "10d",
        "argument": None,
    }
    assert rules[1] == {
        "type": "D!",
        "path": "/var/tmp",
        "mode": "1777",
        "user": "root",
        "group": "root",
        "age": "-",
        "argument": None,
    }
    assert rules[2] == {
        "type": "L",
        "path": "/run/foo",
        "mode": "-",
        "user": "-",
        "group": "-",
        "age": "-",
        "argument": "/usr/share/foo bar",
    }
    assert rules[3] == {
        "type": "R!",
        "path": "/tmp/*",
        "mode": None,
        "user": None,
        "group": None,
        "age": None,
        "argument": None,
    }


def test_parse_tmpfiles_empty_and_short_lines() -> None:
    content = """\
# comment
   
onlyonefield
"""
    assert parse_tmpfiles(content) == {"rules": []}
