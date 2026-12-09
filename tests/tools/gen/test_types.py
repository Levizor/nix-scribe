from __future__ import annotations

import pytest

from nix_scribe.tools.gen import MappedType, map_nix_type


@pytest.mark.parametrize(
    ("nix_type", "expected"),
    [
        ("boolean", MappedType("bool")),
        ("null or boolean", MappedType("bool")),
        ("signed integer", MappedType("int")),
        ("16 bit unsigned integer; between 0 and 65535", MappedType("int")),
        ("floating point number", MappedType("float")),
        ("string", MappedType("str")),
        ("string, not containing newlines or colons", MappedType("str")),
        ("null or (string, not containing newlines or colons)", MappedType("str")),
        ("absolute path, not containing newlines or colons", MappedType("str")),
        ('one of "a", "b"', MappedType("str")),
        ('strings concatenated with "\\n"', MappedType("str")),
        ("list of string", MappedType("list[str]")),
        (
            "list of (string, not containing newlines or colons)",
            MappedType("list[str]"),
        ),
        (
            "list of package",
            MappedType("list[Any]", requires_any=True, requires_pkgs=True),
        ),
        ("package", MappedType("Any", requires_any=True, requires_pkgs=True)),
        ("attribute set of string", MappedType("dict[str, str]")),
        (
            "open submodule of (JSON value)",
            MappedType("dict[str, Any]", requires_any=True),
        ),
        (
            "string or (positive integer, meaning >0)",
            MappedType("str | int"),
        ),
        (
            'one of "default", "all" or list of string',
            MappedType("str | list[str]"),
        ),
        (
            'one of "a or b", "c"',
            MappedType("str"),
        ),
        (
            "string or absolute path",
            MappedType("str"),
        ),
        (
            "signed integer or floating point number",
            MappedType("int | float"),
        ),
        (
            "list of (string or signed integer)",
            MappedType("list[str | int]"),
        ),
        (
            'strings concatenated with "\\n" or (list of string) convertible to it',
            MappedType("str | list[str]"),
        ),
        (
            "package or absolute path",
            MappedType("Any", requires_any=True, requires_pkgs=True),
        ),
    ],
)
def test_map_nix_type(nix_type: str, expected: MappedType) -> None:
    assert map_nix_type(nix_type) == expected
