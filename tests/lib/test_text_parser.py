from nix_scribe.lib.parsers.text import (
    iter_active_lines,
    join_continued_lines,
    parse_lines,
    split_shell_tokens,
    strip_inline_comment,
    strip_quotes,
)


def test_iter_active_lines_and_parse_lines() -> None:
    content = """
    # top comment
    ; semicolon comment
    first value

      second value  
    """
    assert list(iter_active_lines(content, comment_prefixes=("#", ";"))) == [
        "first value",
        "second value",
    ]
    assert parse_lines(content) == [
        "; semicolon comment",
        "first value",
        "second value",
    ]


def test_join_continued_lines() -> None:
    content = """
    # comment
    foo bar \\
        baz qux
    single
    trailing \\
    """
    assert join_continued_lines(content) == [
        "foo bar  baz qux",
        "single",
        "trailing",
    ]


def test_strip_inline_comment_respects_quotes_and_escapes() -> None:
    assert strip_inline_comment("value # comment") == "value"
    assert strip_inline_comment('"a # b" # comment') == '"a # b"'
    assert (
        strip_inline_comment(r'"escaped \" # still" # end') == r'"escaped \" # still"'
    )
    assert strip_inline_comment("a ; b", comment_chars="#;") == "a"


def test_strip_quotes_preserves_single_quote_char() -> None:
    assert strip_quotes('"hello"') == "hello"
    assert strip_quotes("'hello'") == "hello"
    assert strip_quotes('"') == '"'
    assert strip_quotes("'") == "'"
    assert strip_quotes("\"mismatch'") == "\"mismatch'"


def test_split_shell_tokens_fallback() -> None:
    assert split_shell_tokens('foo "bar baz"') == ["foo", "bar baz"]
    assert split_shell_tokens('foo "unterminated bar') == [
        "foo",
        '"unterminated',
        "bar",
    ]
