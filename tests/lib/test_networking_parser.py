from nix_scribe.lib.parsers.networking import parse_host_port


def test_parse_host_port_ipv4_and_hostname() -> None:
    assert parse_host_port("203.0.113.0:500") == ("203.0.113.0", 500)
    assert parse_host_port("engage.cloudflareclient.com:2408") == (
        "engage.cloudflareclient.com",
        2408,
    )
    assert parse_host_port("203.0.113.0:0") == ("203.0.113.0", 0)
    assert parse_host_port("  127.0.0.1:4500  ") == ("127.0.0.1", 4500)


def test_parse_host_port_ipv6() -> None:
    assert parse_host_port("[2001:db8::1]:4500") == ("2001:db8::1", 4500)
    assert parse_host_port("[::1]:1701") == ("::1", 1701)


def test_parse_host_port_invalid() -> None:
    assert parse_host_port("") is None
    assert parse_host_port("203.0.113.0") is None
    assert parse_host_port(":2408") is None
    assert parse_host_port("[::1]") is None
    assert parse_host_port("203.0.113.0:70000") is None
    assert parse_host_port("203.0.113.0:abc") is None
    assert parse_host_port("2001:db8::1:2408") is None
