from nix_scribe.lib.parsers.crypttab import parse_crypttab, parse_crypttab_options


def test_parse_crypttab_empty_and_comments() -> None:
    assert parse_crypttab("") == {"entries": []}
    assert parse_crypttab("# comment\n   \n# another\n") == {"entries": []}


def test_parse_crypttab_entries() -> None:
    content = """\
# /etc/crypttab
cryptroot UUID=1234-5678 none luks,discard,no-read-workqueue,no-write-workqueue
data /dev/nvme0n1p3 /etc/keys/data.key keyfile-offset=512,keyfile-size=4096,keyfile-timeout=10s
bare PARTUUID=abcd-ef01 -
minimal /dev/sda2
ignored_short_line
"""
    parsed = parse_crypttab(content)
    assert parsed["entries"] == [
        {
            "name": "cryptroot",
            "device": "UUID=1234-5678",
            "key_file": None,
            "options": [
                "luks",
                "discard",
                "no-read-workqueue",
                "no-write-workqueue",
            ],
        },
        {
            "name": "data",
            "device": "/dev/nvme0n1p3",
            "key_file": "/etc/keys/data.key",
            "options": [
                "keyfile-offset=512",
                "keyfile-size=4096",
                "keyfile-timeout=10s",
            ],
        },
        {
            "name": "bare",
            "device": "PARTUUID=abcd-ef01",
            "key_file": None,
            "options": [],
        },
        {
            "name": "minimal",
            "device": "/dev/sda2",
            "key_file": None,
            "options": [],
        },
    ]


def test_parse_crypttab_options_string_and_list() -> None:
    assert parse_crypttab_options("luks,discard,keyfile-offset=4096,") == {
        "luks": None,
        "discard": None,
        "keyfile-offset": "4096",
    }
    assert parse_crypttab_options(["tpm2-device=auto", "nofail", "  "]) == {
        "tpm2-device": "auto",
        "nofail": None,
    }
