from nix_scribe.lib.parsers.systemd import (
    SystemdUnit,
    apply_systemd_entries,
    parse_systemd_entries,
    parse_systemd_unit,
    parse_systemd_unit_files,
    unescape_systemd_value,
)


def test_empty_and_comment_only_unit_is_falsy() -> None:
    assert not parse_systemd_unit("")
    assert not parse_systemd_unit("# comment\n   ; indented comment\n\n")
    assert parse_systemd_unit("") == SystemdUnit()


def test_equals_only_delimiter_preserves_colons_and_extra_equals() -> None:
    content = """\
[Timer]
OnCalendar=Mon *-*-* 02:00:00

[Mount]
Options=mode=1777,size=50%

[Service]
Environment=A=B=C
"""
    unit = parse_systemd_unit(content)
    assert unit.get("Timer", "OnCalendar") == "Mon *-*-* 02:00:00"
    assert unit.get("Mount", "Options") == "mode=1777,size=50%"
    assert unit.get("Service", "Environment") == "A=B=C"


def test_comments_ignored_and_inline_hash_semicolon_preserved() -> None:
    content = """\
# full line comment
   ; indented comment
[Service]
Description=keep # hash and ; semicolon
ExecStart=/usr/bin/app --flag=a;b # not a comment
"""
    unit = parse_systemd_unit(content)
    assert unit.get("Service", "Description") == "keep # hash and ; semicolon"
    assert unit.get("Service", "ExecStart") == "/usr/bin/app --flag=a;b # not a comment"


def test_line_continuations_and_interspersed_comments() -> None:
    content = """\
[Service]
ExecStart=/usr/bin/daemon \\
# ignored comment during continuation
; another ignored comment
--alpha \\
--beta
Description=trailing \\
"""
    unit = parse_systemd_unit(content)
    assert unit.get("Service", "ExecStart") == "/usr/bin/daemon  --alpha  --beta"
    assert unit.get("Service", "Description") == "trailing"


def test_blank_line_terminates_continuation_and_comment_backslash_ignored() -> None:
    content = """\
[Service]
# comment ending with backslash \\
First=one
Second=two \\

Third=three
"""
    unit = parse_systemd_unit(content)
    assert unit.get("Service", "First") == "one"
    assert unit.get("Service", "Second") == "two"
    assert unit.get("Service", "Third") == "three"


def test_percent_unescaping_leaves_specifiers_intact() -> None:
    assert unescape_systemd_value("50%%") == "50%"
    assert unescape_systemd_value("%%%%") == "%%"
    assert unescape_systemd_value("date +%%Y-%%m-%%d") == "date +%Y-%m-%d"
    assert unescape_systemd_value("foo@%i.service %%done") == "foo@%i.service %done"

    unit = parse_systemd_unit(
        "[Mount]\nOptions=mode=1777,size=75%%\n\n[Service]\nExecStart=/bin/sh -c 'echo %i %%s'\n"
    )
    assert unit.get("Mount", "Options") == "mode=1777,size=75%"
    assert unit.get("Service", "ExecStart") == "/bin/sh -c 'echo %i %s'"


def test_repeated_keys_and_sections_accumulate() -> None:
    content = """\
[Service]
Environment=FOO=1
Environment=BAR=2

[Service]
Environment=BAZ=3
"""
    unit = parse_systemd_unit(content)
    assert unit.get_all("Service", "Environment") == ["FOO=1", "BAR=2", "BAZ=3"]
    assert unit.get("Service", "Environment") == "BAZ=3"
    assert unit.get_all("Service", "Missing") == []
    assert unit.get("Service", "Missing", "fallback") == "fallback"
    assert unit.section("Missing") == {}

    returned = unit.get_all("Service", "Environment")
    returned.append("MUTATED=1")
    assert unit.get_all("Service", "Environment") == ["FOO=1", "BAR=2", "BAZ=3"]


def test_empty_value_reset_within_and_across_files() -> None:
    base = """\
[Service]
ExecStart=/usr/bin/a
ExecStart=/usr/bin/b
Environment=OLD=1
"""
    reset_and_set = """\
[Service]
ExecStart=
ExecStart=/usr/bin/c
Environment=   
"""
    unit = parse_systemd_unit_files([base, reset_and_set])
    assert unit.get_all("Service", "ExecStart") == ["/usr/bin/c"]
    assert unit.get("Service", "ExecStart") == "/usr/bin/c"
    assert unit.has_key("Service", "Environment") is True
    assert unit.get_all("Service", "Environment") == []
    assert unit.get("Service", "Environment") is None
    assert unit.has_key("Service", "NonExistent") is False


def test_malformed_lines_and_entries_ignored() -> None:
    content = """\
OrphanKey=ignored
[Service]
no_equals_sign
=empty_key
Good=value
[]
AfterEmptySection=ignored
"""
    entries = parse_systemd_entries(content)
    assert entries == [("Service", "Good", "value")]

    sections: dict[str, dict[str, list[str]]] = {}
    apply_systemd_entries(sections, entries)
    assert sections == {"Service": {"Good": ["value"]}}
