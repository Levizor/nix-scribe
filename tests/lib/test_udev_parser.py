from nix_scribe.lib.parsers.udev import parse_udev_rule_tokens, parse_udev_rules


def test_parse_udev_rules_empty_and_comments() -> None:
    content = """
    # Leading comment

      # Indented comment

    """
    assert parse_udev_rules(content) == {"rules": []}


def test_parse_udev_rules_single_lines() -> None:
    content = """\
# Mount removable filesystems under /media
ENV{ID_FS_USAGE}=="filesystem|other|crypto", ENV{UDISKS_FILESYSTEM_SHARED}="1"

SUBSYSTEM=="block", ACTION=="add", TAG+="systemd"
"""
    assert parse_udev_rules(content) == {
        "rules": [
            'ENV{ID_FS_USAGE}=="filesystem|other|crypto", ENV{UDISKS_FILESYSTEM_SHARED}="1"',
            'SUBSYSTEM=="block", ACTION=="add", TAG+="systemd"',
        ]
    }


def test_parse_udev_rules_line_continuations() -> None:
    content = (
        'ENV{ID_FS_USAGE}=="filesystem", \\\n'
        '  ENV{UDISKS_FILESYSTEM_SHARED}="1"\n'
        'SUBSYSTEM=="usb", \\\n'
        '  ATTR{idVendor}=="1234", \\\n'
        '  MODE="0660"\n'
    )
    assert parse_udev_rules(content) == {
        "rules": [
            'ENV{ID_FS_USAGE}=="filesystem", ENV{UDISKS_FILESYSTEM_SHARED}="1"',
            'SUBSYSTEM=="usb", ATTR{idVendor}=="1234", MODE="0660"',
        ]
    }


def test_parse_udev_rules_trailing_continuation_at_eof() -> None:
    content = 'ACTION=="add", \\\n'
    assert parse_udev_rules(content) == {"rules": ['ACTION=="add", ']}


def test_parse_udev_rule_tokens() -> None:
    rule = 'SUBSYSTEM=="usbmon", ENV{TEST}!="0", MODE="0640", GROUP:="wireshark", TAG+="uaccess"'
    assert parse_udev_rule_tokens(rule) == [
        ("SUBSYSTEM", "==", "usbmon"),
        ("ENV{TEST}", "!=", "0"),
        ("MODE", "=", "0640"),
        ("GROUP", ":=", "wireshark"),
        ("TAG", "+=", "uaccess"),
    ]
