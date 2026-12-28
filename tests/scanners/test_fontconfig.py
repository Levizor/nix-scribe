from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.fonts.fontconfig import fontconfig

MOCK_LOCAL_CONF = """\
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <match target="font">
    <edit name="antialias" mode="assign"><bool>true</bool></edit>
    <edit name="hinting" mode="assign"><bool>true</bool></edit>
    <edit name="hintstyle" mode="assign"><const>hintfull</const></edit>
    <edit name="rgba" mode="assign"><const>rgb</const></edit>
    <edit name="lcdfilter" mode="assign"><const>lcdlight</const></edit>
    <edit name="autohint" mode="assign"><bool>true</bool></edit>
    <edit name="embeddedbitmap" mode="assign"><bool>false</bool></edit>
  </match>
  <alias>
    <family>sans-serif</family>
    <prefer>
      <family>Inter</family>
      <family>Noto Sans</family>
    </prefer>
  </alias>
  <alias>
    <family>serif</family>
    <prefer><family>Noto Serif</family></prefer>
  </alias>
  <alias>
    <family>monospace</family>
    <prefer><family>JetBrains Mono</family></prefer>
  </alias>
  <alias>
    <family>emoji</family>
    <prefer><family>Twemoji</family></prefer>
  </alias>
  <alias binding="weak">
    <family>Helvetica</family>
    <default><family>FreeSans</family></default>
  </alias>
</fontconfig>
"""

MOCK_CONF_D_HINTING = """\
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <match target="pattern">
    <edit name="hintstyle" mode="append"><const>hintmedium</const></edit>
  </match>
</fontconfig>
"""

MOCK_CONF_D_NO_BITMAPS = """\
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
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


def test_fontconfig_is_discovered_by_loader() -> None:
    assert "fonts.fontconfig" in ScannerLoader().discover()


def test_fontconfig_empty_root_returns_none(tmp_path: Path) -> None:
    assert fontconfig.scan(SystemContext(tmp_path)) is None


def test_fontconfig_unmapped_or_malformed_returns_none(tmp_path: Path) -> None:
    conf_d = tmp_path / "etc" / "fonts" / "conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "50-user.conf").write_text(
        "<fontconfig><include ignore_missing='yes'>~/.config/fontconfig</include></fontconfig>",
        encoding="utf-8",
    )
    (conf_d / "99-broken.conf").write_text("<fontconfig><broken>", encoding="utf-8")
    (tmp_path / "etc" / "fonts" / "local.conf").write_text(
        "<fontconfig><match target='font'><test name='family'><string>Mono</string></test>"
        "<edit name='antialias'><bool>false</bool></edit></match></fontconfig>",
        encoding="utf-8",
    )

    assert fontconfig.scan(SystemContext(tmp_path)) is None


def test_fontconfig_local_conf_full_mapping(tmp_path: Path) -> None:
    fonts_dir = tmp_path / "etc" / "fonts"
    fonts_dir.mkdir(parents=True)
    (fonts_dir / "local.conf").write_text(MOCK_LOCAL_CONF, encoding="utf-8")

    mod = fontconfig.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.antialias is True
    assert mod.hinting.enable is True
    assert mod.hinting.autohint is True
    assert mod.hinting.style == "full"
    assert mod.subpixel_rgba == "rgb"
    assert mod.subpixel_lcdfilter == "light"
    assert mod.useEmbeddedBitmaps is False
    assert mod.defaultFonts.sansSerif == ["Inter", "Noto Sans"]
    assert mod.defaultFonts.serif == ["Noto Serif"]
    assert mod.defaultFonts.monospace == ["JetBrains Mono"]
    assert mod.defaultFonts.emoji == ["Twemoji"]
    assert mod.aliases["Helvetica"].binding == "weak"
    assert mod.aliases["Helvetica"].default == ["FreeSans"]
    assert mod.resolve_claims() == {"fontconfig"}

    cfg = emit_config(mod, source="fonts.fontconfig", prefix=mod.prefix)
    assert cfg.get(("fonts", "fontconfig", "enable")).value is True
    assert cfg.get(("fonts", "fontconfig", "hinting", "style")).value == "full"
    assert cfg.get(("fonts", "fontconfig", "subpixel", "rgba")).value == "rgb"
    assert cfg.get(("fonts", "fontconfig", "subpixel", "lcdfilter")).value == "light"
    assert cfg.get(("fonts", "fontconfig", "defaultFonts", "sansSerif")).value == [
        "Inter",
        "Noto Sans",
    ]


def test_fontconfig_conf_d_precedence_and_bitmap_rejection(tmp_path: Path) -> None:
    conf_d = tmp_path / "etc" / "fonts" / "conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "10-hinting-medium.conf").write_text(
        MOCK_CONF_D_HINTING, encoding="utf-8"
    )
    (conf_d / "70-no-bitmaps.conf").write_text(MOCK_CONF_D_NO_BITMAPS, encoding="utf-8")
    (conf_d / "30-metric-aliases.conf").write_text(
        "<fontconfig><alias><family>Arial</family><prefer><family>Arimo</family></prefer></alias></fontconfig>",
        encoding="utf-8",
    )
    (tmp_path / "etc" / "fonts" / "local.conf").write_text(
        "<fontconfig><match target='font'><edit name='hintstyle'><const>hintnone</const></edit></match></fontconfig>",
        encoding="utf-8",
    )

    mod = fontconfig.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.hinting.style == "none"
    assert mod.allowBitmaps is False
    # Stock conf.d non-generic aliases are not echoed into fonts.fontconfig.aliases.
    assert not mod.aliases


def test_fontconfig_preserves_numeric_font_names(tmp_path: Path) -> None:
    fonts_dir = tmp_path / "etc" / "fonts"
    fonts_dir.mkdir(parents=True)
    (fonts_dir / "local.conf").write_text(
        "<fontconfig><alias><family>monospace</family><prefer><family>3270</family></prefer></alias></fontconfig>",
        encoding="utf-8",
    )

    mod = fontconfig.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.defaultFonts.monospace == ["3270"]


def test_fontconfig_skips_vendor_conf_d_symlinks(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "share" / "fontconfig" / "conf.default"
    vendor_dir.mkdir(parents=True)
    vendor_file = vendor_dir / "60-latin.conf"
    vendor_file.write_text(
        "<fontconfig><alias><family>monospace</family><prefer><family>DejaVu Sans Mono</family></prefer></alias></fontconfig>",
        encoding="utf-8",
    )
    conf_d = tmp_path / "etc" / "fonts" / "conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "60-latin.conf").symlink_to(
        "/usr/share/fontconfig/conf.default/60-latin.conf"
    )
    conf_avail = tmp_path / "etc" / "fonts" / "conf.avail"
    conf_avail.mkdir(parents=True)
    (conf_avail / "58-dejavu-lgc-sans.conf").write_text(
        "<fontconfig><alias><family>sans-serif</family><prefer><family>DejaVu LGC Sans</family></prefer></alias></fontconfig>",
        encoding="utf-8",
    )
    (conf_d / "58-dejavu-lgc-sans.conf").symlink_to(
        "../conf.avail/58-dejavu-lgc-sans.conf"
    )

    assert fontconfig.scan(SystemContext(tmp_path)) is None

    (conf_d / "99-user.conf").write_text(
        "<fontconfig><alias><family>monospace</family><prefer><family>Fira Code</family></prefer></alias></fontconfig>",
        encoding="utf-8",
    )
    mod = fontconfig.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.defaultFonts.monospace == ["Fira Code"]


@pytest.mark.nix_eval
def test_fontconfig_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    conf_d = tmp_path / "etc" / "fonts" / "conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "70-no-bitmaps.conf").write_text(MOCK_CONF_D_NO_BITMAPS, encoding="utf-8")
    (tmp_path / "etc" / "fonts" / "local.conf").write_text(
        MOCK_LOCAL_CONF, encoding="utf-8"
    )

    mod = fontconfig.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
