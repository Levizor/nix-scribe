from nix_scribe.lib.parsers.gnupg import parse_gpg_conf


def test_parse_gpg_conf_empty_and_comments() -> None:
    content = """\
# comment line
   # indented comment

"""
    assert parse_gpg_conf(content) == {}


def test_parse_gpg_conf_flags_and_values() -> None:
    content = """\
# GnuPG agent configuration
enable-ssh-support
allow-loopback-pinentry
default-cache-ttl 600
max-cache-ttl\t7200
pinentry-program /usr/bin/pinentry-gnome3
debug-level basic
"""
    assert parse_gpg_conf(content) == {
        "enable-ssh-support": None,
        "allow-loopback-pinentry": None,
        "default-cache-ttl": "600",
        "max-cache-ttl": "7200",
        "pinentry-program": "/usr/bin/pinentry-gnome3",
        "debug-level": "basic",
    }


def test_parse_gpg_conf_last_value_wins_and_preserves_hash_in_value() -> None:
    content = """\
default-cache-ttl 300
default-cache-ttl 900
log-file /var/log/gpg#agent.log
"""
    assert parse_gpg_conf(content) == {
        "default-cache-ttl": "900",
        "log-file": "/var/log/gpg#agent.log",
    }
