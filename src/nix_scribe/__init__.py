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
from nix_scribe.lib.claims import (
    Claim,
    ClaimRegistry,
    PackageClaim,
    PortClaim,
    SysctlClaim,
)
from nix_scribe.lib.context import SystemContext, SystemSnapshot
from nix_scribe.lib.diagnostics import Diagnostic, Diagnostics, Severity
from nix_scribe.lib.firewall import (
    FirewallWarning,
    HostFirewallPolicy,
    apply_open_firewall,
)
from nix_scribe.lib.loader import (
    PluginLoadError,
    ScannerLoader,
    discover_entry_point_scanners,
)
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.packages import (
    PackageManager,
    PackageResolver,
    PkgmapPackageResolver,
)
from nix_scribe.lib.packages.managers import BUILTIN_PACKAGE_MANAGERS
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.lib.state import (
    PackageSummary,
    ScannerRecord,
    ScanState,
    ScanStatus,
    ScanSummary,
)
from nix_scribe.lib.target_fs import TargetFS, verify_sudo
from nix_scribe.nixscribe import NixScribe

__all__ = [
    "Asset",
    "BUILTIN_PACKAGE_MANAGERS",
    "Claim",
    "ClaimRegistry",
    "DefaultsMode",
    "Diagnostic",
    "Diagnostics",
    "ExportOptions",
    "FirewallWarning",
    "HostFirewallPolicy",
    "InlineComment",
    "ModularizationLevel",
    "NixModule",
    "NixScribe",
    "PackageClaim",
    "PackageManager",
    "PackageResolver",
    "PackageSummary",
    "PkgmapPackageResolver",
    "PluginLoadError",
    "PortClaim",
    "ScanState",
    "ScanStatus",
    "ScanSummary",
    "Scanner",
    "ScannerLoader",
    "ScannerPhase",
    "ScannerRecord",
    "Severity",
    "SysctlClaim",
    "SystemConfiguration",
    "SystemContext",
    "SystemSnapshot",
    "TargetFS",
    "apply_open_firewall",
    "discover_entry_point_scanners",
    "nix_annotated",
    "nix_raw",
    "nix_with_expr",
    "option",
    "verify_sudo",
]
