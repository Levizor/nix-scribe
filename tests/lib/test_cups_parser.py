from nix_scribe.lib.parsers.cups import parse_cups_config


def test_parse_cups_config_empty_and_comments() -> None:
    content = """\
    # CUPS configuration
    # LogLevel debug

    """
    assert parse_cups_config(content) == {"directives": [], "sections": []}


def test_parse_cups_config_directives_and_sections() -> None:
    content = """\
    # General settings
    LogLevel warn
    Listen localhost:631
    Listen /run/cups/cups.sock
    Browsing Yes
    WebInterface No

    <Location />
      Order allow,deny
      Allow @LOCAL
      Allow from 192.168.1.0/24
    </Location>

    <Policy default>
      JobPrivateAccess default
      <Limit Send-Document Send-URI>
        Require user @OWNER @SYSTEM
        Order deny,allow
      </Limit>
    </Policy>
    """
    parsed = parse_cups_config(content)

    assert parsed["directives"] == [
        {"name": "loglevel", "value": "warn", "raw": "LogLevel warn"},
        {"name": "listen", "value": "localhost:631", "raw": "Listen localhost:631"},
        {
            "name": "listen",
            "value": "/run/cups/cups.sock",
            "raw": "Listen /run/cups/cups.sock",
        },
        {"name": "browsing", "value": "Yes", "raw": "Browsing Yes"},
        {"name": "webinterface", "value": "No", "raw": "WebInterface No"},
    ]

    assert len(parsed["sections"]) == 2
    loc = parsed["sections"][0]
    assert loc["type"] == "location"
    assert loc["arg"] == "/"
    assert loc["directives"] == [
        {"name": "order", "value": "allow,deny", "raw": "Order allow,deny"},
        {"name": "allow", "value": "@LOCAL", "raw": "Allow @LOCAL"},
        {
            "name": "allow",
            "value": "from 192.168.1.0/24",
            "raw": "Allow from 192.168.1.0/24",
        },
    ]

    policy = parsed["sections"][1]
    assert policy["type"] == "policy"
    assert policy["arg"] == "default"
    assert policy["directives"] == [
        {
            "name": "jobprivateaccess",
            "value": "default",
            "raw": "JobPrivateAccess default",
        }
    ]
    assert len(policy["sections"]) == 1
    limit = policy["sections"][0]
    assert limit["type"] == "limit"
    assert limit["arg"] == "Send-Document Send-URI"
    assert len(limit["directives"]) == 2


def test_parse_cups_config_unmatched_closing_tag() -> None:
    content = """\
    </Location>
    LogLevel info
    <Location />
      Order allow,deny
    </Policy>
      Allow all
    </Location>
    """
    parsed = parse_cups_config(content)
    assert parsed["directives"] == [
        {"name": "loglevel", "value": "info", "raw": "LogLevel info"},
    ]
    assert len(parsed["sections"]) == 1
    assert parsed["sections"][0]["directives"] == [
        {"name": "order", "value": "allow,deny", "raw": "Order allow,deny"},
        {"name": "allow", "value": "all", "raw": "Allow all"},
    ]
