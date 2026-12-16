from nix_scribe.lib.parsers.greetd import (
    command_mentions_binary,
    parse_cage_regreet_args,
    parse_gtk_font,
    split_command_head,
)


def test_split_command_head_plain_and_paths() -> None:
    assert split_command_head("agreety --cmd /bin/sh") == ("agreety", " --cmd /bin/sh")
    assert split_command_head("/usr/sbin/agreety --cmd /bin/sh") == (
        "agreety",
        " --cmd /bin/sh",
    )
    assert split_command_head("/usr/bin/tuigreet --time --cmd 'sway -d'") == (
        "tuigreet",
        " --time --cmd 'sway -d'",
    )
    assert split_command_head("tuigreet") == ("tuigreet", "")
    assert split_command_head('"/usr/bin/tuigreet" --time') == ("tuigreet", " --time")


def test_split_command_head_skips_empty_and_env_prefix() -> None:
    assert split_command_head("") is None
    assert split_command_head("   ") is None
    assert split_command_head("XDG_SESSION_TYPE=wayland tuigreet") is None


def test_command_mentions_binary() -> None:
    assert command_mentions_binary("cage -s -- /usr/bin/regreet", "regreet") is True
    assert command_mentions_binary("tuigreet --cmd sway", "regreet") is False
    assert command_mentions_binary("", "regreet") is False


def test_parse_cage_regreet_args_variants() -> None:
    assert parse_cage_regreet_args("cage -s -- regreet") == ["-s"]
    assert parse_cage_regreet_args("dbus-run-session cage -s -d -- regreet") == [
        "-s",
        "-d",
    ]
    assert parse_cage_regreet_args(
        "/usr/bin/dbus-run-session -- /usr/bin/cage -s -m last -- /usr/bin/regreet"
    ) == ["-s", "-m", "last"]
    assert parse_cage_regreet_args("cage -s regreet") == ["-s"]
    assert parse_cage_regreet_args("cage -- regreet") == []


def test_parse_cage_regreet_args_rejects_non_matching_or_extra_flags() -> None:
    assert parse_cage_regreet_args("sway --config /etc/greetd/sway-config") is None
    assert parse_cage_regreet_args("cage -s -- regreet --style /custom.css") is None
    assert parse_cage_regreet_args("cage -s -- regreet && true") is None
    assert parse_cage_regreet_args("tuigreet --cmd sway") is None


def test_parse_gtk_font() -> None:
    assert parse_gtk_font("Cantarell 16") == ("Cantarell", 16)
    assert parse_gtk_font("JetBrains Mono Regular 12") == ("JetBrains Mono Regular", 12)
    assert parse_gtk_font("Cantarell") == ("Cantarell", None)
    assert parse_gtk_font("Cantarell 0") == ("Cantarell 0", None)
    assert parse_gtk_font("Cantarell 12.5") == ("Cantarell 12.5", None)
    assert parse_gtk_font("   ") == ("", None)
