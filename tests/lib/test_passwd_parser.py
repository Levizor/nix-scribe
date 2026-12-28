from nix_scribe.lib.parsers.passwd import (
    PasswdEntry,
    ShadowEntry,
    SubIdEntry,
    parse_passwd,
    parse_shadow,
    parse_subid,
)


def test_parse_passwd() -> None:
    content = """
# comment
root:x:0:0:root:/root:/bin/bash
alice:x:1000:1000:Alice Smith,,,:/home/alice:/usr/bin/zsh
bad:line
invalid_uid:x:abc:100::/home/bad:/bin/sh
"""
    assert parse_passwd(content) == [
        PasswdEntry(
            name="root",
            uid=0,
            gid=0,
            gecos="root",
            home="/root",
            shell="/bin/bash",
        ),
        PasswdEntry(
            name="alice",
            uid=1000,
            gid=1000,
            gecos="Alice Smith,,,",
            home="/home/alice",
            shell="/usr/bin/zsh",
        ),
    ]


def test_parse_shadow() -> None:
    content = """
# comment
root:!:19000:0:99999:7:::
alice:$6$hash:19000:0:99999:7::20500:
short
"""
    assert parse_shadow(content) == {
        "root": ShadowEntry(name="root", password="!", expires=None),
        "alice": ShadowEntry(name="alice", password="$6$hash", expires="20500"),
    }


def test_parse_subid() -> None:
    content = """
# comment
alice:100000:65536
bob:165536:65536
bad:100:notanint
too:few
"""
    assert parse_subid(content) == [
        SubIdEntry(name="alice", start=100000, count=65536),
        SubIdEntry(name="bob", start=165536, count=65536),
    ]
