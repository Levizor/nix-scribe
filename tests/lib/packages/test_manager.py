from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages import (
    DiscoveredPackage,
    PackageManager,
    ResolvedPackage,
)
from tests.mocks.mock_resolver import MockPackageResolver


def test_system_context_packages_empty_when_no_pm(tmp_path):
    context = SystemContext(root=tmp_path, package_managers=[])
    assert context.packages.resolved == ()
    assert context.packages.unmapped == ()


def test_system_context_packages_discovery_and_resolution(tmp_path):
    class MockArchManager(PackageManager):
        name = "pacman"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/pacman")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [
                DiscoveredPackage("ripgrep", repository="arch"),
                DiscoveredPackage("bat", repository="arch"),
                DiscoveredPackage("unmapped-tool", repository="arch"),
            ]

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

    context = SystemContext(
        root=tmp_path,
        package_managers=[MockArchManager],
        package_resolver=resolver,
    )
    pacman_db = tmp_path / "var" / "lib" / "pacman"
    pacman_db.mkdir(parents=True)

    packages = context.packages
    assert len(packages.resolved) == 2
    assert packages.has("ripgrep")
    assert packages.unmapped == (DiscoveredPackage("unmapped-tool", repository="arch"),)

    # Verify cached return
    assert context.packages is packages


def test_system_context_multiple_package_managers_merge(tmp_path):
    class NativeManager(PackageManager):
        name = "pacman"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/pacman")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [DiscoveredPackage("ripgrep", repository="arch")]

    class SecondaryManager(PackageManager):
        name = "flatpak"

        def detect(self, context: SystemContext) -> bool:
            return context.path_exists("var/lib/flatpak/app")

        def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
            return [DiscoveredPackage("com.obsproject.Studio", repository="flathub")]

    resolver = MockPackageResolver(
        mapping={
            ("arch", "ripgrep"): "ripgrep",
            ("flathub", "com.obsproject.Studio"): "obs-studio",
        }
    )

    (tmp_path / "var/lib/pacman").mkdir(parents=True)
    (tmp_path / "var/lib/flatpak/app").mkdir(parents=True)

    context = SystemContext(
        root=tmp_path,
        package_managers=[NativeManager, SecondaryManager],
        package_resolver=resolver,
    )
    assert [pm.name for pm in context.package_managers] == ["pacman", "flatpak"]
    assert context.package_manager is not None
    assert context.package_manager.name == "pacman"

    packages = context.packages
    assert packages.has("ripgrep")
    assert packages.has("obs-studio")
    assert packages.unmapped == ()
