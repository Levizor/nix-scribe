import xml.etree.ElementTree as ET

import pytest

from nix_scribe.lib.parsers.fontconfig import parse_fontconfig


def test_parse_empty_and_malformed_xml() -> None:
    assert parse_fontconfig("") == {}
    assert parse_fontconfig("   \n\t ") == {}
    assert parse_fontconfig("<other><match/></other>") == {}
    with pytest.raises(ET.ParseError):
        parse_fontconfig("<fontconfig><unclosed>")


def test_parse_match_edits_with_doctype() -> None:
    xml = """\
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <match target="font">
    <edit name="antialias" mode="assign"><bool>true</bool></edit>
    <edit name="hinting" mode="assign"><bool>false</bool></edit>
    <edit name="hintstyle" mode="assign"><const>hintfull</const></edit>
    <edit name="rgba" mode="assign"><const>rgb</const></edit>
    <edit name="lcdfilter" mode="assign"><const>lcdlight</const></edit>
    <edit name="autohint" mode="assign"><bool>yes</bool></edit>
    <edit name="embeddedbitmap" mode="assign"><bool>no</bool></edit>
  </match>
</fontconfig>
"""
    parsed = parse_fontconfig(xml)
    assert parsed == {
        "edits": {
            "antialias": True,
            "hinting": False,
            "hintstyle": "hintfull",
            "rgba": "rgb",
            "lcdfilter": "lcdlight",
            "autohint": True,
            "embeddedbitmap": False,
        }
    }


def test_parse_match_pattern_and_skips_conditional_or_scan() -> None:
    xml = """\
<fontconfig>
  <match target="pattern">
    <edit name="hintstyle" mode="append"><const>hintslight</const></edit>
  </match>
  <match target="font">
    <test name="family"><string>Terminus</string></test>
    <edit name="antialias" mode="assign"><bool>false</bool></edit>
  </match>
  <match target="scan">
    <edit name="antialias" mode="assign"><bool>false</bool></edit>
  </match>
</fontconfig>
"""
    assert parse_fontconfig(xml) == {"edits": {"hintstyle": "hintslight"}}


def test_parse_aliases_and_deduplication() -> None:
    xml = """\
<fontconfig>
  <alias binding="same">
    <family>sans-serif</family>
    <prefer>
      <family>Inter</family>
      <family>Noto Sans</family>
      <family>Inter</family>
    </prefer>
  </alias>
  <alias binding="weak">
    <family>Helvetica</family>
    <accept><family>Liberation Sans</family></accept>
    <default><family>FreeSans</family></default>
  </alias>
</fontconfig>
"""
    assert parse_fontconfig(xml) == {
        "aliases": {
            "sans-serif": {
                "binding": "same",
                "prefer": ["Inter", "Noto Sans"],
            },
            "Helvetica": {
                "binding": "weak",
                "accept": ["Liberation Sans"],
                "default": ["FreeSans"],
            },
        }
    }


def test_parse_selectfont_reject_bitmap() -> None:
    xml = """\
<fontconfig>
  <selectfont>
    <rejectfont>
      <pattern>
        <patelt name="scalable"><bool>false</bool></patelt>
      </pattern>
    </rejectfont>
  </selectfont>
</fontconfig>
"""
    assert parse_fontconfig(xml) == {"reject_patterns": [{"scalable": False}]}
