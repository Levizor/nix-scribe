from nix_scribe.lib.parsers.mkinitcpio import parse_mkinitcpio

ARCH_MKINITCPIO = """\
# vim:set ft=sh
MODULES=(btrfs nvidia)
BINARIES=()
FILES=()
HOOKS=(base systemd autodetect microcode modconf kms keyboard sd-vconsole block filesystems fsck)
"""

MULTILINE_MKINITCPIO = """\
HOOKS=(
    base
    udev # udev initramfs
    autodetect
    keyboard
    keymap
    consolefont
    block
    filesystems
)
HOOKS+=(resume)
"""


def test_parse_mkinitcpio_empty_and_comments() -> None:
    assert parse_mkinitcpio("") == {}
    assert parse_mkinitcpio("# comment\n   # another\n") == {}


def test_parse_mkinitcpio_single_line_arrays() -> None:
    parsed = parse_mkinitcpio(ARCH_MKINITCPIO)
    assert parsed["MODULES"] == ["btrfs", "nvidia"]
    assert parsed["BINARIES"] == []
    assert parsed["HOOKS"] == [
        "base",
        "systemd",
        "autodetect",
        "microcode",
        "modconf",
        "kms",
        "keyboard",
        "sd-vconsole",
        "block",
        "filesystems",
        "fsck",
    ]


def test_parse_mkinitcpio_multiline_and_append() -> None:
    parsed = parse_mkinitcpio(MULTILINE_MKINITCPIO)
    assert parsed["HOOKS"] == [
        "base",
        "udev",
        "autodetect",
        "keyboard",
        "keymap",
        "consolefont",
        "block",
        "filesystems",
        "resume",
    ]


def test_parse_mkinitcpio_quoted_string_syntax() -> None:
    parsed = parse_mkinitcpio('HOOKS="base udev keymap block filesystems"\n')
    assert parsed["HOOKS"] == ["base", "udev", "keymap", "block", "filesystems"]


def test_parse_mkinitcpio_preserves_single_quote_char() -> None:
    assert parse_mkinitcpio('HOOKS="\n')["HOOKS"] == ['"']
