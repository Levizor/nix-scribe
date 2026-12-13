import pytest

from nix_scribe.lib.parsers.zram import ZramSize, parse_zram_size


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("min(ram, 8192)", ZramSize(ram_fraction=1.0, max_mib=8192.0)),
        ("min(ram / 2, 4096)", ZramSize(ram_fraction=0.5, max_mib=4096.0)),
        ("min(8192, ram * 0.5)", ZramSize(ram_fraction=0.5, max_mib=8192.0)),
        (
            "min(50 / 100 * ram, 8589934592 / 1024 / 1024)",
            ZramSize(ram_fraction=0.5, max_mib=8192.0),
        ),
        ("ram", ZramSize(ram_fraction=1.0)),
        ("ram / 2", ZramSize(ram_fraction=0.5)),
        ("ram * 0.75", ZramSize(ram_fraction=0.75)),
        ("2 * ram", ZramSize(ram_fraction=2.0)),
        ("50 / 100 * ram", ZramSize(ram_fraction=0.5)),
        ("4096", ZramSize(max_mib=4096.0)),
        ("4 * 1024", ZramSize(max_mib=4096.0)),
    ],
)
def test_parse_zram_size_valid(expr: str, expected: ZramSize) -> None:
    result = parse_zram_size(expr)
    assert result is not None
    if expected.ram_fraction is None:
        assert result.ram_fraction is None
    else:
        assert result.ram_fraction == pytest.approx(expected.ram_fraction)
    if expected.max_mib is None:
        assert result.max_mib is None
    else:
        assert result.max_mib == pytest.approx(expected.max_mib)


@pytest.mark.parametrize(
    "expr",
    [
        "",
        "   ",
        "ram + 1024",
        "max(ram, 4096)",
        "ram * ram",
        "ram / 0",
        "-4096",
        "0",
        "invalid syntax (",
        "True",
        "unknown_var",
    ],
)
def test_parse_zram_size_invalid_or_unsupported(expr: str) -> None:
    assert parse_zram_size(expr) is None
