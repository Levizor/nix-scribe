import pytest

from nix_scribe.lib.parsers.limine import (
    parse_limine_cfg,
    parse_limine_conf,
    parse_limine_uri,
)


def test_parse_limine_conf_modern_globals_and_entries():
    content = """\
# Limine 8+ config
${WALL}=boot():/splash.png
timeout: 5
default_entry: 1
editor_enabled: no
wallpaper: boot():/a.png
wallpaper: boot():/b.png
interface_branding: My OS: Dev
TERM_FOREGROUND: 001122

/Linux
    protocol: linux
    kernel_path: boot():/vmlinuz-linux
    resolution: 1920x1080x32

//Fallback
    protocol: linux
    kernel_path: boot():/vmlinuz-linux
"""
    parsed = parse_limine_conf(content)
    assert parsed["legacy"] is False
    assert parsed["globals"] == {
        "timeout": ["5"],
        "default_entry": ["1"],
        "editor_enabled": ["no"],
        "wallpaper": ["boot():/a.png", "boot():/b.png"],
        "interface_branding": ["My OS: Dev"],
        "term_foreground": ["001122"],
    }
    assert len(parsed["entries"]) == 2
    assert parsed["entries"][0] == {
        "title": "Linux",
        "depth": 1,
        "options": {
            "protocol": ["linux"],
            "kernel_path": ["boot():/vmlinuz-linux"],
            "resolution": ["1920x1080x32"],
        },
    }
    assert parsed["entries"][1]["title"] == "Fallback"
    assert parsed["entries"][1]["depth"] == 2


def test_parse_limine_cfg_legacy():
    content = """\
# Legacy Limine config
TIMEOUT=10
EDITOR_ENABLED=yes
TERM_WALLPAPER=boot:///bg.bmp
TERM_BACKDROP=000000

:Arch Linux
    PROTOCOL=linux
    RESOLUTION=1280x720x32
"""
    parsed = parse_limine_cfg(content)
    assert parsed["legacy"] is True
    assert parsed["globals"] == {
        "timeout": ["10"],
        "editor_enabled": ["yes"],
        "term_wallpaper": ["boot:///bg.bmp"],
        "term_backdrop": ["000000"],
    }
    assert parsed["entries"] == [
        {
            "title": "Arch Linux",
            "depth": 1,
            "options": {
                "protocol": ["linux"],
                "resolution": ["1280x720x32"],
            },
        }
    ]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("boot():/limine-splash.png", ("boot()", "/limine-splash.png")),
        ("boot():///EFI/limine/bg.png#deadbeef", ("boot()", "/EFI/limine/bg.png")),
        ("BOOT(1):/wall.bmp", ("boot(1)", "/wall.bmp")),
        ("uuid(1234-5678):/boot/bg.jpg", ("uuid(1234-5678)", "/boot/bg.jpg")),
        ("boot():/../etc/passwd", None),
        ("boot():/a/../b.png", None),
        ("boot():/dir/a..b.png", ("boot()", "/dir/a..b.png")),
        ("boot():/", None),
        ("", None),
        ("not-a-uri", None),
    ],
)
def test_parse_limine_uri(raw: str, expected: tuple[str, str] | None):
    assert parse_limine_uri(raw) == expected
