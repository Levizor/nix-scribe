from nix_scribe.lib.parsers.fail2ban import (
    coerce_fail2ban_atom,
    parse_fail2ban_ini,
    split_fail2ban_list,
)


def test_preserves_default_without_leaking_into_jails() -> None:
    content = """\
[DEFAULT]
bantime = 1h
maxretry = 5

[sshd]
enabled = true
port = 2222
"""
    parsed = parse_fail2ban_ini(content)
    assert parsed == {
        "DEFAULT": {"bantime": "1h", "maxretry": "5"},
        "sshd": {"enabled": "true", "port": "2222"},
    }


def test_multiline_continuations_and_interpolations() -> None:
    content = """\
[DEFAULT]
ignoreip = 127.0.0.1/8 ::1
    10.0.0.0/8 ; internal net
    # skipped comment
    192.168.1.0/24, 172.16.0.0/12
logpath =
    %(syslog_authpriv)s
    /var/log/custom.log
"""
    parsed = parse_fail2ban_ini(content)
    assert parsed == {
        "DEFAULT": {
            "ignoreip": "127.0.0.1/8 ::1\n10.0.0.0/8\n192.168.1.0/24, 172.16.0.0/12",
            "logpath": "%(syslog_authpriv)s\n/var/log/custom.log",
        }
    }


def test_comments_and_delimiters() -> None:
    content = """\
# full line hash
; full line semicolon
orphan = ignored

[nginx-http-auth] ; inline section comment
enabled : true
action = iptables-multiport[name=HTTP, port="http,https"]
pattern = foo;bar #keep
"""
    parsed = parse_fail2ban_ini(content)
    assert parsed == {
        "nginx-http-auth": {
            "enabled": "true",
            "action": 'iptables-multiport[name=HTTP, port="http,https"]',
            "pattern": "foo;bar #keep",
        }
    }


def test_duplicate_sections_merge_preserving_case() -> None:
    content = """\
[Definition]
logLevel = DEBUG

[Definition]
logtarget = SYSLOG
"""
    parsed = parse_fail2ban_ini(content)
    assert parsed == {"Definition": {"logLevel": "DEBUG", "logtarget": "SYSLOG"}}


def test_split_fail2ban_list() -> None:
    raw = "127.0.0.1/8, ::1\n  10.0.0.0/8   192.168.1.0/24,"
    assert split_fail2ban_list(raw) == [
        "127.0.0.1/8",
        "::1",
        "10.0.0.0/8",
        "192.168.1.0/24",
    ]
    assert split_fail2ban_list("   ") == []


def test_coerce_fail2ban_atom() -> None:
    assert coerce_fail2ban_atom("true") is True
    assert coerce_fail2ban_atom("False") is False
    assert coerce_fail2ban_atom("42") == 42
    assert coerce_fail2ban_atom("-1") == -1
    assert coerce_fail2ban_atom("1.5") == 1.5
    assert coerce_fail2ban_atom("10m") == "10m"
    assert coerce_fail2ban_atom("inf") == "inf"
    assert coerce_fail2ban_atom("nan") == "nan"
    assert coerce_fail2ban_atom("auto") == "auto"
