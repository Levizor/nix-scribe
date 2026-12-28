"""Public API surface for nix-scribe."""

from nix_scribe.export import (
    DefaultsMode,
    ExportOptions,
    InlineComment,
    ModularizationLevel,
    SystemConfiguration,
    nix_annotated,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.claims import Claim, ClaimRegistry, PackageClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.loader import (
    PluginLoadError,
    ScannerLoader,
    discover_entry_point_scanners,
)
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.packages import (
    DummyPackageResolver,
    PackageManager,
    PackageResolver,
    PkgmapPackageResolver,
)
from nix_scribe.lib.packages.managers import BUILTIN_PACKAGE_MANAGERS
from nix_scribe.lib.registry import Scanner, ScannerPhase, ScannerRegistry
from nix_scribe.lib.state import ScanState
from nix_scribe.nixscribe import NixScribe

__all__ = [
    "Asset",
    "BUILTIN_PACKAGE_MANAGERS",
    "Claim",
    "ClaimRegistry",
    "DefaultsMode",
    "DummyPackageResolver",
    "ExportOptions",
    "InlineComment",
    "ModularizationLevel",
    "NixModule",
    "NixScribe",
    "PackageClaim",
    "PackageManager",
    "PackageResolver",
    "PkgmapPackageResolver",
    "PluginLoadError",
    "ScanState",
    "Scanner",
    "ScannerLoader",
    "ScannerPhase",
    "ScannerRegistry",
    "SystemConfiguration",
    "SystemContext",
    "discover_entry_point_scanners",
    "nix_annotated",
    "nix_raw",
    "nix_with_expr",
    "option",
]
