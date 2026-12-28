import json

import pytest

from nix_scribe.lib.parsers.json import parse_json


def test_parse_json_valid_object() -> None:
    content = """\
    {
      "storage-driver": "overlay2",
      "live-restore": true,
      "log-opts": {
        "max-size": "10m",
        "max-file": "3"
      },
      "registry-mirrors": ["https://mirror.example.com"],
      "max-concurrent-downloads": 5
    }
    """
    assert parse_json(content) == {
        "storage-driver": "overlay2",
        "live-restore": True,
        "log-opts": {"max-size": "10m", "max-file": "3"},
        "registry-mirrors": ["https://mirror.example.com"],
        "max-concurrent-downloads": 5,
    }


def test_parse_json_empty_or_whitespace() -> None:
    assert parse_json("") == {}
    assert parse_json("   \n\t  ") == {}


def test_parse_json_malformed_raises() -> None:
    with pytest.raises(json.JSONDecodeError):
        parse_json("{not valid json")


def test_parse_json_non_object_root_raises() -> None:
    for raw in ('["a", "b"]', '"hello"', "null"):
        with pytest.raises(ValueError, match="Expected top-level JSON object"):
            parse_json(raw)
