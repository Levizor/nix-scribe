import pytest

from nix_scribe.lib.parsers.time import (
    is_valid_timezone,
    parse_adjtime,
    parse_localtime_target,
    parse_timezone_file,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("UTC", True),
        ("Etc/UTC", True),
        ("Etc/GMT+5", True),
        ("Europe/Berlin", True),
        ("America/Argentina/Buenos_Aires", True),
        ("America/Port-au-Prince", True),
        ("right/UTC", True),
        ("", False),
        ("Europe/New York", False),
        ("Europe/Berlin\n", False),
        ("/Europe/Berlin", False),
        ("Europe/Berlin/", False),
        ("Europe//Berlin", False),
        ("../UTC", False),
        ("./UTC", False),
        ("posix", False),
        ("right", False),
    ],
)
def test_is_valid_timezone(value: str, expected: bool) -> None:
    assert is_valid_timezone(value) is expected


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/usr/share/zoneinfo/Europe/Berlin", "Europe/Berlin"),
        ("../usr/share/zoneinfo/America/New_York", "America/New_York"),
        (
            "../../usr/share/zoneinfo/America/Argentina/Buenos_Aires",
            "America/Argentina/Buenos_Aires",
        ),
        ("/usr/share/zoneinfo/UTC", "UTC"),
        ("/usr/share/zoneinfo/Etc/UTC", "Etc/UTC"),
        ("/usr/share/zoneinfo/Etc/GMT-2", "Etc/GMT-2"),
        ("/usr/share/zoneinfo/posix/Europe/Berlin", "Europe/Berlin"),
        ("/usr/share/zoneinfo/right/UTC", "right/UTC"),
        ("/etc/zoneinfo/Europe/Warsaw", "Europe/Warsaw"),
        ("zoneinfo/Europe/Warsaw", "Europe/Warsaw"),
        ("/usr/lib/zoneinfo/Asia/Tokyo", "Asia/Tokyo"),
        (
            "/nix/store/abc123-tzdata-2026f/share/zoneinfo/Europe/Warsaw",
            "Europe/Warsaw",
        ),
        ("/usr/share/zoneinfo/", None),
        ("/usr/share/zoneinfo/posix", None),
        ("/usr/share/zoneinfo/posix/", None),
        ("/usr/share/zoneinfo/right", None),
        ("/usr/share/zoneinfo/../foo", None),
        ("/usr/share/zoneinfo/Invalid Zone", None),
        ("/etc/custom-localtime", None),
        ("", None),
    ],
)
def test_parse_localtime_target(target: str, expected: str | None) -> None:
    assert parse_localtime_target(target) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("Europe/Berlin\n", "Europe/Berlin"),
        ("  Etc/UTC  \n", "Etc/UTC"),
        ("# comment\n\nAmerica/Chicago\n", "America/Chicago"),
        ("Europe/Paris # local\n", "Europe/Paris"),
        ("not a valid timezone\n", None),
        ("# only comments\n\n", None),
        ("", None),
    ],
)
def test_parse_timezone_file(content: str, expected: str | None) -> None:
    assert parse_timezone_file(content) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("0.000000 1700000000 0.000000\n1700000000\nLOCAL\n", "LOCAL"),
        ("0.0 0 0.0\r\n0\r\nLOCAL \r\n", "LOCAL"),
        ("0.000000 1700000000 0.000000\n1700000000\nUTC\n", "UTC"),
        ("0.0 0 0.0\n0\nUTC", "UTC"),
        ("0.0 0 0.0\n0\n", None),
        ("0.0 0 0.0\n0\nUNKNOWN\n", None),
        ("", None),
    ],
)
def test_parse_adjtime(content: str, expected: str | None) -> None:
    assert parse_adjtime(content) == expected
