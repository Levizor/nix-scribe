from nix_scribe.lib.parsers.fstab import parse_fstab, parse_mount_options

SAMPLE_FSTAB = """\
# /etc/fstab: static file system information.
UUID=1234-5678  /          ext4   defaults,noatime              0 1
tmpfs           /tmp       tmpfs  rw,nosuid,nodev,size=4G,huge=within_size 0 0
/dev/sda2       /mnt/my\\040drive  ext4  defaults
"""


def test_parse_fstab_entries() -> None:
    result = parse_fstab(SAMPLE_FSTAB)
    entries = result["entries"]
    assert len(entries) == 3

    assert entries[0] == {
        "fs_spec": "UUID=1234-5678",
        "mount_point": "/",
        "fs_type": "ext4",
        "options": ["defaults", "noatime"],
        "dump": 0,
        "passno": 1,
    }
    assert entries[1] == {
        "fs_spec": "tmpfs",
        "mount_point": "/tmp",
        "fs_type": "tmpfs",
        "options": ["rw", "nosuid", "nodev", "size=4G", "huge=within_size"],
        "dump": 0,
        "passno": 0,
    }
    assert entries[2] == {
        "fs_spec": "/dev/sda2",
        "mount_point": "/mnt/my drive",
        "fs_type": "ext4",
        "options": ["defaults"],
        "dump": 0,
        "passno": 0,
    }


def test_parse_fstab_empty_and_malformed_lines() -> None:
    content = """\
# comment only
   # indented comment

incomplete /only-two
also incomplete /three
"""
    assert parse_fstab(content) == {"entries": []}


def test_parse_fstab_invalid_dump_passno_defaults_to_zero() -> None:
    result = parse_fstab("tmpfs /tmp tmpfs defaults bad1 bad2\n")
    assert result["entries"][0]["dump"] == 0
    assert result["entries"][0]["passno"] == 0


def test_parse_mount_options_string_and_list() -> None:
    assert parse_mount_options("mode=1777,strictatime,nosuid,nodev,size=2G") == {
        "mode": "1777",
        "strictatime": None,
        "nosuid": None,
        "nodev": None,
        "size": "2G",
    }
    assert parse_mount_options(["rw", "huge=advise", ""]) == {
        "rw": None,
        "huge": "advise",
    }
