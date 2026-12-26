from nix_scribe.lib.parsers.group import parse_group


def test_parse_group_empty_and_comments() -> None:
    content = """
    # /etc/group

    """
    assert parse_group(content) == {}


def test_parse_group_entries() -> None:
    content = """\
root:x:0:
wireshark:x:987:alice, bob
# skipped comment
malformed:line
badgid:x:notanint:alice
:x:1001:noname
"""
    assert parse_group(content) == {
        "root": {"gid": 0, "members": []},
        "wireshark": {"gid": 987, "members": ["alice", "bob"]},
    }
