import plistlib
from xml.parsers.expat import ExpatError

import pytest

from nix_scribe.lib.parsers.plist import parse_plist_dict


def test_parse_plist_dict_bare_dict() -> None:
    content = """\
<dict>
  <key>organization</key>
  <string>acme</string>
  <key>auto_connect</key>
  <integer>1</integer>
  <key>enabled</key>
  <true/>
  <key>disabled</key>
  <false/>
  <key>ratio</key>
  <real>1.5</real>
</dict>
"""
    assert parse_plist_dict(content) == {
        "organization": "acme",
        "auto_connect": 1,
        "enabled": True,
        "disabled": False,
        "ratio": 1.5,
    }


def test_parse_plist_dict_wrapped_plist_with_array() -> None:
    content = """\
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>configs</key>
  <array>
    <dict>
      <key>override_warp_endpoint</key>
      <string>203.0.113.10:500</string>
    </dict>
  </array>
</dict>
</plist>
"""
    assert parse_plist_dict(content) == {
        "configs": [{"override_warp_endpoint": "203.0.113.10:500"}]
    }


def test_parse_plist_dict_empty_non_dict_and_malformed() -> None:
    assert parse_plist_dict("") == {}
    assert parse_plist_dict("<plist><string>x</string></plist>") == {}
    with pytest.raises(ExpatError):
        parse_plist_dict("<dict><broken")
    with pytest.raises(plistlib.InvalidFileException):
        parse_plist_dict("<array><string>x</string></array>")
