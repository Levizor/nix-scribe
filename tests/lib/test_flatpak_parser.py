import pytest

from nix_scribe.lib.packages.managers.flatpak import (
    is_valid_flatpak_app_id,
    parse_flatpak_ref_remote,
)


@pytest.mark.parametrize(
    "app_id",
    [
        "com.obsproject.Studio",
        "org.prismlauncher.PrismLauncher",
        "com.google.AndroidStudio",
        "io.gitlab.librewolf-community",
        "io.github.user.My_App",
        "org.kde.dolphin",
    ],
)
def test_is_valid_flatpak_app_id_accepts_valid_ids(app_id: str) -> None:
    assert is_valid_flatpak_app_id(app_id) is True


@pytest.mark.parametrize(
    "app_id",
    [
        "",
        ".hidden.app.id",
        "foo",
        "foo.bar",
        "com.example.",
        ".com.example.App",
        "com.example..App",
        "com.example.App/x86_64",
        "README",
    ],
)
def test_is_valid_flatpak_app_id_rejects_invalid_ids(app_id: str) -> None:
    assert is_valid_flatpak_app_id(app_id) is False


def test_parse_flatpak_ref_remote_extracts_app_remote() -> None:
    assert parse_flatpak_ref_remote(
        (
            "refs",
            "remotes",
            "flathub",
            "app",
            "com.obsproject.Studio",
            "x86_64",
            "stable",
        )
    ) == ("flathub", "com.obsproject.Studio")


def test_parse_flatpak_ref_remote_ignores_runtimes_and_invalid_paths() -> None:
    assert (
        parse_flatpak_ref_remote(
            ("refs", "remotes", "flathub", "runtime", "org.freedesktop.Platform")
        )
        is None
    )
    assert parse_flatpak_ref_remote(("refs", "remotes", "flathub", "app")) is None
    assert (
        parse_flatpak_ref_remote(
            ("refs", "remotes", ".hidden", "app", "com.obsproject.Studio")
        )
        is None
    )
    assert (
        parse_flatpak_ref_remote(("refs", "remotes", "flathub", "app", "not-an-app-id"))
        is None
    )
    assert (
        parse_flatpak_ref_remote(
            ("refs", "heads", "flathub", "app", "com.obsproject.Studio")
        )
        is None
    )
