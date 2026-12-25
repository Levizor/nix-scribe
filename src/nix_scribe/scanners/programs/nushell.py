"""Scan for Nushell and installed Nushell plugins.

Checks for the `nu` executable on PATH and maps installed `nu_plugin_*`
binaries on PATH to `pkgs.nushellPlugins.<attr>` (verified against nixpkgs).
Arch ships `nushell` with `nu_plugin_formats`, `nu_plugin_gstat`,
`nu_plugin_polars`, and `nu_plugin_query` alongside internal/example plugins
(`custom_values`, `example`, `inc`, `stress_internals`) that have no nixpkgs
package and are intentionally skipped. `nushellPlugins.semver` is omitted
because it is EOL in nixpkgs and throws on evaluation. Plugins currently marked
`meta.broken = true` in nixpkgs (`bson`, `dbus`, `highlight`, `net`, `units`)
are also omitted so emitted configs evaluate cleanly without `allowBroken`.
Vendor autoload scripts under `/usr/share/nushell/vendor/autoload` are not
mapped to `interactiveShellInit` because they are package-owned distro files
rather than administrator configuration.
"""

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.nushell import Nushell

nushell = Scanner("programs.nushell")

NUSHELL_PLUGINS: dict[str, str] = {
    "nu_plugin_desktop_notifications": "desktop_notifications",
    "nu_plugin_formats": "formats",
    "nu_plugin_gstat": "gstat",
    "nu_plugin_hcl": "hcl",
    "nu_plugin_polars": "polars",
    "nu_plugin_query": "query",
    "nu_plugin_skim": "skim",
}


@nushell.scanner()
def scan(context: SystemContext) -> Nushell | None:
    if not context.find_executable_path("nu"):
        return None

    plugins = sorted(
        name
        for binary, name in NUSHELL_PLUGINS.items()
        if context.find_executable_path(binary)
    )

    mod = Nushell(enable=True)
    if plugins:
        mod.plugins = nix_with_expr(
            "pkgs.nushellPlugins", [nix_raw(name) for name in plugins]
        )
        mod.claim(*(f"nushellPlugins.{name}" for name in plugins))
    return mod
