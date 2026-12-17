"""Scan for Steam, compatibility tools, and optional Steam utilities.

Detects /usr/bin/steam (Arch, Fedora, Valve .deb), /usr/games/steam (Ubuntu
steam-installer), /usr/share/applications/steam.desktop, system-wide
compatibilitytools.d tools for extraCompatPackages, gamescope/mangohud for
extraPackages, and /usr/bin/protontricks.
"""

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.steam import Steam

steam = Scanner("programs.steam")

# Ubuntu's steam-installer places the wrapper in /usr/games/steam, which is not
# in SystemContext's default binary search paths.
STEAM_PATHS = [
    "/usr/games/steam",
    "/usr/share/applications/steam.desktop",
]

COMPAT_TOOLS_DIRS = (
    "/usr/share/steam/compatibilitytools.d",
    "/usr/local/share/steam/compatibilitytools.d",
)
COMPAT_TOOL_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("ge-proton", "proton-ge"), "proton-ge-bin"),
    (("proton-cachyos",), "proton-cachyos-bin"),
    (("luxtorpeda",), "luxtorpeda-bin"),
    (("steamtinkerlaunch",), "steamtinkerlaunch"),
    (("steam-play-none",), "steam-play-none"),
)
STEAM_EXTRA_BINARIES: tuple[tuple[str, str], ...] = (
    ("gamescope", "gamescope"),
    ("mangohud", "mangohud"),
)


@steam.scanner()
def scan(context: SystemContext) -> Steam | None:
    if not context.find_executable_path("steam") and not any(
        context.path_exists(p) for p in STEAM_PATHS
    ):
        return None

    mod = Steam(enable=True)
    if context.find_executable_path("protontricks"):
        mod.protontricks_enable = True

    compat_attrs: set[str] = set()
    for compat_dir in COMPAT_TOOLS_DIRS:
        if not context.path_exists(compat_dir):
            continue
        for entry in context.list_directory(compat_dir):
            lowered = entry.lower()
            for tokens, attr in COMPAT_TOOL_RULES:
                if any(token in lowered for token in tokens):
                    compat_attrs.add(attr)
    if context.find_executable_path("steamtinkerlaunch"):
        compat_attrs.add("steamtinkerlaunch")
    if compat_attrs:
        sorted_compat = sorted(compat_attrs)
        mod.extraCompatPackages = nix_with_expr(
            "pkgs", [nix_raw(attr) for attr in sorted_compat]
        )
        # Claim Steam-only compatibility tools so they are not duplicated in systemPackages.
        mod.claim(*sorted_compat)

    extra_attrs = sorted(
        pkg
        for binary, pkg in STEAM_EXTRA_BINARIES
        if context.find_executable_path(binary)
    )
    if extra_attrs:
        # Leave unclaimed: extraPackages only exposes binaries inside Steam's FHS sandbox.
        mod.extraPackages = nix_with_expr(
            "pkgs", [nix_raw(attr) for attr in extra_attrs]
        )

    return mod
