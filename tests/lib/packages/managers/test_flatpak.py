from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages import (
    DiscoveredPackage,
    FlatpakManager,
    InstallReason,
    clear_package_managers,
    register_package_manager,
    set_package_resolver,
)


@pytest.fixture(autouse=True)
def cleanup():
    clear_package_managers()
    register_package_manager(FlatpakManager)
    set_package_resolver(None)
    yield
    clear_package_managers()
    set_package_resolver(None)


def _add_flatpak_app(base: Path, app_id: str, remote: str | None = None) -> None:
    (base / "app" / app_id / "x86_64" / "stable").mkdir(parents=True)
    if remote is not None:
        ref_dir = (
            base / "repo" / "refs" / "remotes" / remote / "app" / app_id / "x86_64"
        )
        ref_dir.mkdir(parents=True)
        (ref_dir / "stable").write_text("0123456789abcdef\n")


def test_flatpak_manager_detect(tmp_path: Path) -> None:
    context = SystemContext(root=tmp_path)
    manager = FlatpakManager()
    assert manager.detect(context) is False

    (tmp_path / "home" / "alice" / ".local" / "share" / "flatpak" / "app").mkdir(
        parents=True
    )
    assert manager.detect(context) is True


def test_flatpak_manager_discovers_system_and_user_apps_with_remotes(
    tmp_path: Path,
) -> None:
    sys_base = tmp_path / "var" / "lib" / "flatpak"
    user_base = tmp_path / "home" / "alice" / ".local" / "share" / "flatpak"

    _add_flatpak_app(sys_base, "com.google.AndroidStudio", remote="flathub")
    _add_flatpak_app(sys_base, "org.prismlauncher.PrismLauncher", remote="flathub")
    _add_flatpak_app(user_base, "com.obsproject.Studio", remote="flathub")
    # Duplicate across system and user installations should be emitted once.
    _add_flatpak_app(user_base, "org.prismlauncher.PrismLauncher", remote="flathub")
    # App without a matching remote ref falls back to "flatpak".
    _add_flatpak_app(user_base, "org.example.LocalApp", remote=None)

    # Runtimes must never be emitted.
    (sys_base / "runtime" / "org.freedesktop.Platform" / "x86_64" / "24.08").mkdir(
        parents=True
    )
    # Stale remote ref with no installed app directory must not be emitted.
    stale_ref = (
        sys_base
        / "repo"
        / "refs"
        / "remotes"
        / "flathub"
        / "app"
        / "org.example.RemovedApp"
        / "x86_64"
    )
    stale_ref.mkdir(parents=True)
    (stale_ref / "stable").write_text("deadbeef\n")
    # Hidden/invalid entries under app/ must be skipped.
    (sys_base / "app" / ".removed").mkdir(parents=True)
    (sys_base / "app" / "stray-file").write_text("")

    packages = FlatpakManager().discover_packages(SystemContext(root=tmp_path))

    assert packages == [
        DiscoveredPackage(
            name="com.google.AndroidStudio",
            repository="flathub",
            reason=InstallReason.EXPLICIT,
        ),
        DiscoveredPackage(
            name="com.obsproject.Studio",
            repository="flathub",
            reason=InstallReason.EXPLICIT,
        ),
        DiscoveredPackage(
            name="org.example.LocalApp",
            repository="flatpak",
            reason=InstallReason.EXPLICIT,
        ),
        DiscoveredPackage(
            name="org.prismlauncher.PrismLauncher",
            repository="flathub",
            reason=InstallReason.EXPLICIT,
        ),
    ]


def test_flatpak_manager_system_context_detection(tmp_path: Path) -> None:
    sys_base = tmp_path / "var" / "lib" / "flatpak"
    _add_flatpak_app(sys_base, "com.obsproject.Studio", remote="flathub")

    context = SystemContext(root=tmp_path)
    assert len(context.package_managers) == 1
    assert isinstance(context.package_managers[0], FlatpakManager)
    assert isinstance(context.package_manager, FlatpakManager)
    assert context.package_manager.name == "flatpak"
    assert context.package_manager.distro == "flatpak"
