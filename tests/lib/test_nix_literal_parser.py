from __future__ import annotations

import math

import pytest

from nix_scribe.lib.nixpkgs_data import extract_option_default
from nix_scribe.lib.parsers.nix_literal import parse_nix_literal


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("true", True),
        ("false", False),
        ("  true\n", True),
        ("0", 0),
        ("42", 42),
        ("-10", -10),
        ("0.5", 0.5),
        ("-3.14", -3.14),
        (".25", 0.25),
        ("1.", 1.0),
        ("1e3", 1000.0),
        ("1.5e-2", 0.015),
        ('""', ""),
        ('"us"', "us"),
        ('"en_US.UTF-8"', "en_US.UTF-8"),
        (r'"hello\nworld\t\"quoted\"\\end\r"', 'hello\nworld\t"quoted"\\end\r'),
        (r'"literal \${not_interp}"', "literal ${not_interp}"),
        ('[ "localhost" ]', ["localhost"]),
        ("[ 1 2 -3 ]", [1, 2, -3]),
        ('[ "a b" "c" ]', ["a b", "c"]),
        (
            '[\n  "0.nixos.pool.ntp.org"\n  "1.nixos.pool.ntp.org"\n]',
            ["0.nixos.pool.ntp.org", "1.nixos.pool.ntp.org"],
        ),
        ("[ true false 1.5 ]", [True, False, 1.5]),
    ],
)
def test_parse_nix_literal_valid(text: str, expected: object) -> None:
    ok, value = parse_nix_literal(text)
    assert ok is True
    assert value == expected
    assert type(value) is type(expected)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "null",
        "[ ]",
        "[]",
        "{ }",
        "{}",
        "{ a = 1; }",
        '{ "udisks2.conf" = { defaults = { encryption = "luks2"; }; }; }',
        "pkgs.bash",
        "config.services.avahi.enable",
        "!config.boot.isContainer",
        '"${pkgs.bash}/bin/bash"',
        '"prefix ${foo} suffix"',
        '"/nix/store/abc123-pkg/bin/tool"',
        '[ "/nix/store/abc123-pkg" ]',
        '"a" + "b"',
        '"a" "b"',
        '"unterminated',
        '"trailing escape\\',
        "[ [ 1 ] ]",
        "[ { a = 1; } ]",
        "[ null ]",
        "[ pkgs.foo ]",
        '[ "a" + "b" ]',
        '[ "a"+"b" ]',
        "''\n  hello\n''",
        "''\n  ${pkgs.foo}\n''",
        "./relative/path",
        "/etc/hosts",
        "+1",
        "1_000",
        "1.2.3",
        "nan",
        "inf",
    ],
)
def test_parse_nix_literal_rejected(text: str) -> None:
    ok, value = parse_nix_literal(text)
    assert ok is False
    assert value is None


def test_extract_option_default() -> None:
    assert extract_option_default(
        {"default": {"_type": "literalExpression", "text": "true"}}
    ) == (
        True,
        True,
    )
    assert extract_option_default({"default": {"text": '"us"'}}) == (True, "us")
    assert extract_option_default({"default": "41641"}) == (True, 41641)
    assert extract_option_default({"default": True}) == (True, True)
    assert extract_option_default({"default": 22}) == (True, 22)
    assert extract_option_default({"default": 1.5}) == (True, 1.5)
    assert extract_option_default({"default": ["localhost"]}) == (True, ["localhost"])

    # Rejected cases: defaultText, missing default, None, empty collections, store paths, expressions
    assert extract_option_default(
        {
            "default": {"text": "true"},
            "defaultText": {"text": "!config.boot.isContainer"},
        }
    ) == (False, None)
    assert extract_option_default({"type": "boolean"}) == (False, None)
    assert extract_option_default({"default": None}) == (False, None)
    assert extract_option_default({"default": []}) == (False, None)
    assert extract_option_default({"default": {}}) == (False, None)
    assert extract_option_default(
        {"default": {"_type": "literalMD", "text": "true"}}
    ) == (
        False,
        None,
    )
    assert extract_option_default({"default": ["/nix/store/abc-pkg"]}) == (False, None)
    assert extract_option_default({"default": [{"a": 1}]}) == (False, None)
    assert extract_option_default({"default": math.nan}) == (False, None)
    assert extract_option_default({"default": "pkgs.hello"}) == (False, None)
