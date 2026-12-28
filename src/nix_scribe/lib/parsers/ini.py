import configparser

from nix_scribe.lib.parsers.scalars import parse_bool

__all__ = ["parse_bool", "parse_gkeyfile", "parse_ini"]


def parse_ini(
    content: str,
    preserve_case: bool = True,
    *,
    delimiters: tuple[str, ...] = ("=", ":"),
    comment_prefixes: tuple[str, ...] = ("#", ";"),
) -> dict[str, dict[str, str]]:
    """
    Parses INI configuration into a nested dictionary
    """

    parser = configparser.ConfigParser(
        interpolation=None,
        strict=False,
        delimiters=delimiters,
        comment_prefixes=comment_prefixes,
    )

    if preserve_case:
        parser.optionxform = str

    parser.read_string(content)

    return {section: dict(parser.items(section)) for section in parser.sections()}


def parse_gkeyfile(content: str) -> dict[str, dict[str, str]]:
    """Parses GLib GKeyFile INI (`=` delimiter, `#` comments, keeping `;` as list separator)."""
    return parse_ini(content, delimiters=("=",), comment_prefixes=("#",))
