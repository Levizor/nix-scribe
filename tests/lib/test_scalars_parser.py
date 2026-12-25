from nix_scribe.lib.parsers.scalars import parse_bool, parse_int, parse_number


def test_parse_int_valid_values_and_bounds() -> None:
    assert parse_int(0) == 0
    assert parse_int(42) == 42
    assert parse_int(-5) == -5
    assert parse_int("  123  ") == 123
    assert parse_int("0", minimum=0) == 0
    assert parse_int("65535", minimum=0, maximum=65535) == 65535


def test_parse_int_rejects_invalid_and_out_of_bounds() -> None:
    assert parse_int(None) is None
    assert parse_int(True) is None
    assert parse_int(False) is None
    assert parse_int(1.0) is None
    assert parse_int("") is None
    assert parse_int("   ") is None
    assert parse_int("3.14") is None
    assert parse_int("abc") is None
    assert parse_int("-1", minimum=0) is None
    assert parse_int("0", minimum=1) is None
    assert parse_int("65536", minimum=0, maximum=65535) is None


def test_parse_number_valid_values_and_coerce_int() -> None:
    assert parse_number(5) == 5
    assert isinstance(parse_number(5), int)
    assert parse_number(2.5) == 2.5
    assert parse_number("  0.5 ") == 0.5
    assert parse_number("3.0") == 3.0
    assert isinstance(parse_number("3.0"), float)
    assert parse_number("3.0", coerce_int=True) == 3
    assert isinstance(parse_number("3.0", coerce_int=True), int)
    assert parse_number(4.0, coerce_int=True) == 4
    assert isinstance(parse_number(4.0, coerce_int=True), int)
    assert parse_number("0", minimum=0) == 0
    assert parse_number("1.5", minimum=0, maximum=2.0) == 1.5


def test_parse_number_rejects_invalid_non_finite_and_out_of_bounds() -> None:
    assert parse_number(None) is None
    assert parse_number(True) is None
    assert parse_number(False) is None
    assert parse_number("") is None
    assert parse_number("   ") is None
    assert parse_number("abc") is None
    assert parse_number(float("nan")) is None
    assert parse_number(float("inf")) is None
    assert parse_number("nan") is None
    assert parse_number("inf") is None
    assert parse_number("-inf") is None
    assert parse_number("-0.1", minimum=0) is None
    assert parse_number("2.1", maximum=2.0) is None


def test_parse_bool_reexport() -> None:
    assert parse_bool("true") is True
    assert parse_bool("false") is False
    assert parse_bool("invalid") is None
