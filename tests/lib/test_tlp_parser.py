from nix_scribe.lib.parsers.tlp import parse_tlp_config


def test_parse_tlp_config_comments_and_blank_lines() -> None:
    content = """\
# Full-line comment

   # Indented comment
#TLP_ENABLE=1
"""
    assert parse_tlp_config(content) == {"entries": []}


def test_parse_tlp_config_assignments_and_appends() -> None:
    content = """\
CPU_SCALING_GOVERNOR_ON_AC="performance"
CPU_SCALING_GOVERNOR_ON_BAT=powersave
START_CHARGE_THRESH_BAT0=75
USB_DENYLIST="1111:2222 3333:4444"
USB_DENYLIST+="5555:6666"
RUNTIME_PM_DRIVER_DENYLIST=""
"""
    assert parse_tlp_config(content) == {
        "entries": [
            {
                "key": "CPU_SCALING_GOVERNOR_ON_AC",
                "op": "=",
                "value": "performance",
            },
            {
                "key": "CPU_SCALING_GOVERNOR_ON_BAT",
                "op": "=",
                "value": "powersave",
            },
            {"key": "START_CHARGE_THRESH_BAT0", "op": "=", "value": "75"},
            {
                "key": "USB_DENYLIST",
                "op": "=",
                "value": "1111:2222 3333:4444",
            },
            {"key": "USB_DENYLIST", "op": "+=", "value": "5555:6666"},
            {"key": "RUNTIME_PM_DRIVER_DENYLIST", "op": "=", "value": ""},
        ]
    }


def test_parse_tlp_config_inline_comments_and_quotes() -> None:
    content = """\
CPU_BOOST_ON_AC=1 # enable turbo on AC
USB_DENYLIST="1111:2222 3333:4444" # mouse and keyboard
SINGLE='val # inside single quotes' # trailing comment
DOUBLE="val # inside double quotes" # trailing comment
ESCAPED="foo \\"bar\\" baz"
EMPTY_UNQUOTED= # comment only
"""
    assert parse_tlp_config(content) == {
        "entries": [
            {"key": "CPU_BOOST_ON_AC", "op": "=", "value": "1"},
            {
                "key": "USB_DENYLIST",
                "op": "=",
                "value": "1111:2222 3333:4444",
            },
            {"key": "SINGLE", "op": "=", "value": "val # inside single quotes"},
            {"key": "DOUBLE", "op": "=", "value": "val # inside double quotes"},
            {"key": "ESCAPED", "op": "=", "value": 'foo "bar" baz'},
            {"key": "EMPTY_UNQUOTED", "op": "=", "value": ""},
        ]
    }


def test_parse_tlp_config_ignores_malformed_lines() -> None:
    content = """\
not an assignment
123INVALID=1
VALID_KEY=ok
"""
    assert parse_tlp_config(content) == {
        "entries": [{"key": "VALID_KEY", "op": "=", "value": "ok"}]
    }
