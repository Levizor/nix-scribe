from nix_scribe.lib.parsers.nsswitch import parse_nsswitch


def test_parse_nsswitch_basic() -> None:
    content = """\
# /etc/nsswitch.conf
passwd:         files systemd
group:          files systemd
hosts:          files mdns4_minimal [NOTFOUND=return] dns
"""
    assert parse_nsswitch(content) == {
        "passwd": ["files", "systemd"],
        "group": ["files", "systemd"],
        "hosts": ["files", "mdns4_minimal", "dns"],
    }


def test_parse_nsswitch_inline_comments_and_multiple_actions() -> None:
    content = """\
hosts: mymachines mdns_minimal [NOTFOUND=return] resolve [!UNAVAIL=return] files myhostname dns # comment
"""
    assert parse_nsswitch(content) == {
        "hosts": [
            "mymachines",
            "mdns_minimal",
            "resolve",
            "files",
            "myhostname",
            "dns",
        ],
    }


def test_parse_nsswitch_line_continuations() -> None:
    content = """\
hosts: files \\
       mdns4_minimal [NOTFOUND=return] \\
       dns mdns4
"""
    assert parse_nsswitch(content) == {
        "hosts": ["files", "mdns4_minimal", "dns", "mdns4"],
    }


def test_parse_nsswitch_empty_and_malformed_lines() -> None:
    content = """\
# only comments
malformed line without colon
: missing_db
empty_db:
"""
    assert parse_nsswitch(content) == {"empty_db": []}
