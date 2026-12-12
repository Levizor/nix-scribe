from nix_scribe.lib.parsers.chrony import parse_chrony_config, parse_chrony_sources


def test_parse_chrony_config_comments_and_blank_lines() -> None:
    content = """\
    # hash comment
    % percent comment
    ! exclamation comment
    ; semicolon comment

      ! indented Arch-style comment
    pool 2.arch.pool.ntp.org iburst
    rtcsync
    """
    result = parse_chrony_config(content)
    assert result == {
        "directives": [
            {
                "name": "pool",
                "args": ["2.arch.pool.ntp.org", "iburst"],
                "raw": "pool 2.arch.pool.ntp.org iburst",
            },
            {
                "name": "rtcsync",
                "args": [],
                "raw": "rtcsync",
            },
        ]
    }


def test_parse_chrony_config_case_normalization_and_multiple_directives() -> None:
    content = """\
    SERVER ntp1.example.com iburst nts
    Server ntp2.example.com iburst nts
    Makestep 1.0 3
    allow 192.168.0.0/16
    allow 10.0.0.0/8
    """
    result = parse_chrony_config(content)
    assert [d["name"] for d in result["directives"]] == [
        "server",
        "server",
        "makestep",
        "allow",
        "allow",
    ]
    assert result["directives"][0]["args"] == ["ntp1.example.com", "iburst", "nts"]
    assert result["directives"][2]["args"] == ["1.0", "3"]


def test_parse_chrony_config_empty() -> None:
    assert parse_chrony_config("") == {"directives": []}
    assert parse_chrony_config("# only comments\n! another\n") == {"directives": []}


def test_parse_chrony_sources_filters_non_source_directives() -> None:
    content = """\
    # /etc/chrony/sources.d/local.sources
    server 192.0.2.1 iburst
    pool ntp.example.org iburst maxsources 4
    peer 192.0.2.2
    rtcsync
    makestep 1 3
    """
    result = parse_chrony_sources(content)
    assert [d["name"] for d in result["directives"]] == ["server", "pool", "peer"]
    assert result["directives"][0]["args"] == ["192.0.2.1", "iburst"]
    assert result["directives"][1]["args"] == [
        "ntp.example.org",
        "iburst",
        "maxsources",
        "4",
    ]
    assert result["directives"][2]["args"] == ["192.0.2.2"]
