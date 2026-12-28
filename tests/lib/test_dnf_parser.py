from nix_scribe.lib.parsers.dnf import (
    is_bootstrap_cmdline,
    nevra_to_name,
    normalize_dnf_repo,
    parse_dnf5_nevras,
    parse_dnf_cmdline,
)


def test_is_bootstrap_cmdline() -> None:
    assert is_bootstrap_cmdline("dnf --installroot=/mnt install bash") is True
    assert is_bootstrap_cmdline("dnf install ripgrep") is False


def test_parse_dnf_cmdline_install_and_remove() -> None:
    subcmd, pkgs = parse_dnf_cmdline(
        "dnf install -y --setopt=foo=bar ripgrep.x86_64 fd"
    )
    assert subcmd == "install"
    assert pkgs == {"ripgrep", "fd"}

    subcmd, pkgs = parse_dnf_cmdline("dnf remove htop")
    assert subcmd == "remove"
    assert pkgs == {"htop"}

    assert parse_dnf_cmdline("dnf update") == (None, set())


def test_normalize_dnf_repo() -> None:
    assert normalize_dnf_repo("updates", "fedora_42") == "fedora_42"
    assert normalize_dnf_repo("0" * 32, "fedora_42") == "fedora_42"
    assert normalize_dnf_repo("rpmfusion-free", "fedora_42") == "rpmfusion-free"


def test_nevra_to_name_and_parse_nevras() -> None:
    assert nevra_to_name("ripgrep-14.1.0-1.fc42.x86_64") == "ripgrep"
    assert nevra_to_name("bad") is None
    content = '[nevras."ripgrep-14.1.0-1.fc42.x86_64"]\nfrom_repo = "fedora"\n'
    assert parse_dnf5_nevras(content) == {"ripgrep": "fedora"}
