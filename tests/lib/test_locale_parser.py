from nix_scribe.lib.parsers.locale import parse_locale_gen

ARCH_LOCALE_GEN = """\
# Configuration file for locale-gen
#
#aa_DJ.UTF-8 UTF-8
#aa_DJ ISO-8859-1
en_US.UTF-8 UTF-8
de_DE.UTF-8 UTF-8
nl_NL\tISO-8859-1
sr_RS@latin UTF-8 # inline comment
de_DE@euro   ISO-8859-15
"""


def test_parse_locale_gen_empty_and_comments() -> None:
    assert parse_locale_gen("") == []
    assert parse_locale_gen("# just a comment\n   # indented comment\n\n") == []


def test_parse_locale_gen_standard_entries() -> None:
    assert parse_locale_gen(ARCH_LOCALE_GEN) == [
        ("en_US.UTF-8", "UTF-8"),
        ("de_DE.UTF-8", "UTF-8"),
        ("nl_NL", "ISO-8859-1"),
        ("sr_RS@latin", "UTF-8"),
        ("de_DE@euro", "ISO-8859-15"),
    ]


def test_parse_locale_gen_ignores_malformed_lines() -> None:
    content = """\
only_one_token
en_US.UTF-8 UTF-8
too many tokens here
"""
    assert parse_locale_gen(content) == [("en_US.UTF-8", "UTF-8")]


def test_parse_locale_gen_preserves_raw_case() -> None:
    assert parse_locale_gen("en_US.utf8 utf8\n") == [("en_US.utf8", "utf8")]
