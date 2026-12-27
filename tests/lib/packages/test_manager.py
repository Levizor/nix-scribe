import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages import (
    DiscoveredPackage,
    PackageManager,
    ResolvedPackage,
    clear_package_managers,
    get_registered_package_managers,
    register_package_manager,
    set_package_resolver,
)
from tests.mocks.mock_resolver import MockPackageResolver


@pytest.fixture(autouse=True)
def cleanup():
    clear_package_managers()
    set_package_resolver(None)
    yield
    clear_package_managers()
    set_package_resolver(None)


def test_package_manager_registry():
    class DummyPackageManager(PackageManager):
        name = "dummy"
        distro = "generic"

        def detect(self, context: SystemContext) -> bool:
            return True

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [DiscoveredPackage("nano", repository="generic")]

    register_package_manager(DummyPackageManager)
    assert DummyPackageManager in get_registered_package_managers()

    clear_package_managers()
    assert get_registered_package_managers() == []


def test_system_context_packages_empty_when_no_pm(tmp_path):
    context = SystemContext(root=tmp_path)
    assert context.packages.packages == []
    assert context.packages.unmapped == []


def test_system_context_packages_discovery_and_resolution(tmp_path):
    class MockArchManager(PackageManager):
        name = "pacman"
        distro = "arch"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/pacman")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [
                DiscoveredPackage("ripgrep", repository="arch"),
                DiscoveredPackage("bat", repository="arch"),
                DiscoveredPackage("unmapped-tool", repository="arch"),
            ]

    register_package_manager(MockArchManager)

    resolver = MockPackageResolver(
        mapping={
            ("arch", "ripgrep"): "ripgrep",
            ("arch", "bat"): ResolvedPackage(
                name="bat",
                original=DiscoveredPackage("bat", repository="arch"),
            ),
            ("arch", "unmapped-tool"): None,
        }
    )
    set_package_resolver(resolver)

    context = SystemContext(root=tmp_path)
    pacman_db = tmp_path / "var" / "lib" / "pacman"
    pacman_db.mkdir(parents=True)

    packages = context.packages
    assert len(packages.packages) == 2
    assert packages.has("ripgrep")
    assert packages.unmapped == [DiscoveredPackage("unmapped-tool", repository="arch")]

    # Verify cached return
    assert context.packages is packages


def test_system_context_multiple_package_managers_merge(tmp_path):
    class NativeManager(PackageManager):
        name = "pacman"
        distro = "arch"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/pacman")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [DiscoveredPackage("ripgrep", repository="arch")]

    class SecondaryManager(PackageManager):
        name = "flatpak"
        distro = "flatpak"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/flatpak/app")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [DiscoveredPackage("com.obsproject.Studio", repository="flathub")]

    register_package_manager(NativeManager)
    register_package_manager(SecondaryManager)

    resolver = MockPackageResolver(
        mapping={
            ("arch", "ripgrep"): "ripgrep",
            ("flathub", "com.obsproject.Studio"): "obs-studio",
        }
    )
    set_package_resolver(resolver)

    (tmp_path / "var/lib/pacman").mkdir(parents=True)
    (tmp_path / "var/lib/flatpak/app").mkdir(parents=True)

    context = SystemContext(root=tmp_path)
    assert [pm.name for pm in context.package_managers] == ["pacman", "flatpak"]
    assert context.package_manager is not None
    assert context.package_manager.name == "pacman"

    packages = context.packages
    assert packages.has("ripgrep")
    assert packages.has("obs-studio")
    assert packages.unmapped == []
