from nix_scribe.lib.parsers.sudoers import (
    SudoersRule,
    parse_sudoers,
    parse_sudoers_rule,
)


def test_parse_sudoers_empty():
    result = parse_sudoers("")
    assert result["defaults"] == []
    assert result["rules"] == []
    assert result["includes"] == []
    assert result["raw_lines"] == []


def test_parse_sudoers_comments_and_blanks():
    content = """
    # This is a comment
    # Another comment line

    """
    result = parse_sudoers(content)
    assert result["raw_lines"] == []
    assert result["defaults"] == []
    assert result["rules"] == []


def test_parse_sudoers_defaults():
    content = """
    Defaults env_reset
    Defaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    Defaults env_keep += "TERMINFO TERMINFO_DIRS"
    """
    result = parse_sudoers(content)
    assert len(result["defaults"]) == 3
    assert result["defaults"][2] == 'Defaults env_keep += "TERMINFO TERMINFO_DIRS"'


def test_parse_sudoers_rules():
    content = "%wheel ALL=(ALL:ALL) NOPASSWD: ALL\n"
    result = parse_sudoers(content)
    assert len(result["rules"]) == 1
    assert result["rules"][0] == "%wheel ALL=(ALL:ALL) NOPASSWD: ALL"


def test_parse_sudoers_custom_rules():
    content = """
    root ALL=(ALL:ALL) ALL
    alice ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx
    %developers ALL=(ALL) /usr/bin/git
    """
    result = parse_sudoers(content)
    assert len(result["rules"]) == 3
    assert (
        result["raw_lines"][1]
        == "alice ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx"
    )


def test_parse_sudoers_rule_tags_and_variants():
    assert parse_sudoers_rule("%wheel ALL=(ALL:ALL) NOPASSWD: ALL") == SudoersRule(
        principal="%wheel",
        host="ALL",
        runas="ALL:ALL",
        tags=("NOPASSWD",),
        command="ALL",
    )
    assert parse_sudoers_rule(
        "%wheel  ALL=(ALL:ALL)    NOPASSWD:SETENV: ALL"
    ) == SudoersRule(
        principal="%wheel",
        host="ALL",
        runas="ALL:ALL",
        tags=("NOPASSWD", "SETENV"),
        command="ALL",
    )
    assert parse_sudoers_rule(
        "%wheel ALL=(ALL:ALL) SETENV:NOPASSWD: ALL"
    ) == SudoersRule(
        principal="%wheel",
        host="ALL",
        runas="ALL:ALL",
        tags=("SETENV", "NOPASSWD"),
        command="ALL",
    )
    assert parse_sudoers_rule(
        "%wheel ALL=(ALL:ALL) NOPASSWD: SETENV: ALL"
    ) == SudoersRule(
        principal="%wheel",
        host="ALL",
        runas="ALL:ALL",
        tags=("NOPASSWD", "SETENV"),
        command="ALL",
    )
    assert parse_sudoers_rule(
        "alice ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart nginx"
    ) == SudoersRule(
        principal="alice",
        host="ALL",
        runas="ALL",
        tags=("NOPASSWD",),
        command="/usr/bin/systemctl restart nginx",
    )
    assert parse_sudoers_rule("root ALL=(ALL:ALL) ALL") == SudoersRule(
        principal="root",
        host="ALL",
        runas="ALL:ALL",
        tags=(),
        command="ALL",
    )


def test_parse_sudoers_rule_non_rules():
    assert parse_sudoers_rule("") is None
    assert parse_sudoers_rule("# %wheel ALL=(ALL:ALL) NOPASSWD: ALL") is None
    assert parse_sudoers_rule("Defaults env_reset") is None
    assert parse_sudoers_rule('Defaults secure_path="/usr/bin:/bin"') is None
    assert parse_sudoers_rule("User_Alias ADMINS = alice, bob") is None
    assert parse_sudoers_rule("@includedir /etc/sudoers.d") is None
    assert parse_sudoers_rule("@include /etc/sudoers.local") is None


def test_parse_sudoers_includes():
    content = """
    @includedir /etc/sudoers.d
    @include /etc/sudoers.local
    %wheel ALL=(ALL) ALL
    """
    result = parse_sudoers(content)
    assert result["includes"] == [
        "@includedir /etc/sudoers.d",
        "@include /etc/sudoers.local",
    ]
    assert result["rules"] == ["%wheel ALL=(ALL) ALL"]
