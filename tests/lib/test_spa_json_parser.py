import pytest

from nix_scribe.lib.parsers.spa_json import parse_spa_json


def test_parse_spa_json_empty_and_comments() -> None:
    assert parse_spa_json("") == {}
    assert parse_spa_json("# comment only\n   # another comment\n") == {}


def test_parse_spa_json_standard_json_object() -> None:
    content = """\
    {
      "context.properties": {
        "default.clock.rate": 44100,
        "resample.disable": true
      }
    }
    """
    assert parse_spa_json(content) == {
        "context.properties": {
            "default.clock.rate": 44100,
            "resample.disable": True,
        }
    }


def test_parse_spa_json_pipewire_conf_syntax() -> None:
    content = """\
    # PipeWire clock configuration
    context.properties = {
        default.clock.rate          = 48000
        default.clock.allowed-rates = [ 44100 48000 96000 ]
        default.clock.quantum       = 1024
        default.clock.min-quantum   = 32
        default.clock.max-quantum   = 2048
        node.latency                = 128/48000
        channelmix.upmix            = false
        gain.factor                 = -1.5
        optional.value              = null
    }
    """
    assert parse_spa_json(content) == {
        "context.properties": {
            "default.clock.rate": 48000,
            "default.clock.allowed-rates": [44100, 48000, 96000],
            "default.clock.quantum": 1024,
            "default.clock.min-quantum": 32,
            "default.clock.max-quantum": 2048,
            "node.latency": "128/48000",
            "channelmix.upmix": False,
            "gain.factor": -1.5,
            "optional.value": None,
        }
    }


def test_parse_spa_json_wireplumber_rules_and_hex_ids() -> None:
    content = """\
    monitor.bluez.rules = [
      {
        matches = [
          {
            device.name = "~bluez_card.*"
            device.product.id = "0x0cd3"
            device.vendor.id = "usb:054c"
            raw.hex = 0x0cd3
          }
        ]
        actions = {
          update-props = {
            bluez5.a2dp.ldac.quality = "hq"
          }
        }
      }
    ]
    """
    assert parse_spa_json(content) == {
        "monitor.bluez.rules": [
            {
                "matches": [
                    {
                        "device.name": "~bluez_card.*",
                        "device.product.id": "0x0cd3",
                        "device.vendor.id": "usb:054c",
                        "raw.hex": "0x0cd3",
                    }
                ],
                "actions": {
                    "update-props": {
                        "bluez5.a2dp.ldac.quality": "hq",
                    }
                },
            }
        ]
    }


def test_parse_spa_json_quoted_strings_with_escapes_and_hash() -> None:
    content = r"""
    context.properties = {
        node.description = "Line #1 \"Studio\""
        escaped.path = "a\\b\nc"
    }
    """
    assert parse_spa_json(content) == {
        "context.properties": {
            "node.description": 'Line #1 "Studio"',
            "escaped.path": "a\\b\nc",
        }
    }


def test_parse_spa_json_trailing_commas_and_duplicate_sections() -> None:
    content = """\
    context.properties = {
        default.clock.rate = 48000,
    },
    context.properties = {
        default.clock.quantum = 512,
    }
    context.modules = [
        { name = libpipewire-module-rt, },
    ]
    context.modules = [
        { name = libpipewire-module-loopback }
    ]
    """
    assert parse_spa_json(content) == {
        "context.properties": {
            "default.clock.rate": 48000,
            "default.clock.quantum": 512,
        },
        "context.modules": [
            {"name": "libpipewire-module-rt"},
            {"name": "libpipewire-module-loopback"},
        ],
    }


@pytest.mark.parametrize(
    "bad_input",
    [
        "[ 1 2 3 ]",
        "context.properties = { key = ",
        'context.properties = { key = "unterminated }',
        "{ key = 1 } trailing",
        "context.properties = { key = [1, 2 }",
        "}",
    ],
)
def test_parse_spa_json_invalid_raises(bad_input: str) -> None:
    with pytest.raises(ValueError):
        parse_spa_json(bad_input)
