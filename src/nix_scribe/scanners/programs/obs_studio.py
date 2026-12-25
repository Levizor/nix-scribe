"""Detect OBS Studio installation, virtual camera setup, and installed plugins.

Checks for the `obs` executable in PATH, inspects /etc/modules and
/etc/modules-load.d/ (via `parse_modules`) for `v4l2loopback` to set
`programs.obs-studio.enableVirtualCamera`, and scans system OBS plugin
directories across Arch (/usr/lib), Fedora (/usr/lib64), Debian/Ubuntu
multiarch (/usr/lib/<arch>-linux-gnu), and shared data (/usr/share/obs) for
known `pkgs.obs-studio-plugins.*` plugins.
"""

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kernel import parse_modules
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.obs_studio import ObsStudio

obs_studio = Scanner("programs.obs_studio")

MODULES_PATHS = [
    "/etc/modules",
    "/etc/modules-load.d",
]

PLUGIN_DIRS = (
    "/usr/lib/obs-plugins",
    "/usr/lib64/obs-plugins",
    "/usr/lib/x86_64-linux-gnu/obs-plugins",
    "/usr/lib/aarch64-linux-gnu/obs-plugins",
    "/usr/share/obs/obs-plugins",
)

# Keys are plugin basenames (without .so) matched against lib/*.so and
# /usr/share/obs/obs-plugins/<name>. Legacy obs-ndi maps to distroav, and
# built-in OBS plugins (e.g. obs-websocket) are intentionally omitted.
KNOWN_PLUGINS: dict[str, str] = {
    "advanced-scene-switcher": "advanced-scene-switcher",
    "distroav": "distroav",
    "droidcam-obs": "droidcam-obs",
    "input-overlay": "input-overlay",
    "liblooking-glass-obs": "looking-glass-obs",
    "linux-pipewire-audio": "obs-pipewire-audio-capture",
    "linux-vkcapture": "obs-vkcapture",
    "looking-glass-obs": "looking-glass-obs",
    "move-transition": "obs-move-transition",
    "obs-backgroundremoval": "obs-backgroundremoval",
    "obs-gstreamer": "obs-gstreamer",
    "obs-move-transition": "obs-move-transition",
    "obs-multi-rtmp": "obs-multi-rtmp",
    "obs-ndi": "distroav",
    "obs-pipewire-audio-capture": "obs-pipewire-audio-capture",
    "obs-source-record": "obs-source-record",
    "obs-teleport": "obs-teleport",
    "obs-vaapi": "obs-vaapi",
    "obs-vkcapture": "obs-vkcapture",
    "obs-vnc": "obs-vnc",
    "obs-wayland-hotkeys": "obs-wayland-hotkeys",
    "source-record": "obs-source-record",
    "waveform": "waveform",
    "wlrobs": "wlrobs",
}


def _scan_plugins(context: SystemContext) -> list[str]:
    found: set[str] = set()
    for plugin_dir in PLUGIN_DIRS:
        if not context.is_dir(plugin_dir):
            continue
        is_share_dir = plugin_dir.startswith("/usr/share/")
        for entry in context.list_directory(plugin_dir):
            if not is_share_dir and not entry.endswith(".so"):
                continue
            name = entry if is_share_dir else entry.removesuffix(".so")
            attr = KNOWN_PLUGINS.get(name)
            if attr:
                found.add(attr)
    return sorted(found)


@obs_studio.scanner()
def scan(context: SystemContext) -> ObsStudio | None:
    if not context.find_executable_path("obs"):
        return None

    mod = ObsStudio(enable=True)
    modules_config = ConfigReader(
        context, parse_modules
    ).read_merge_configs_from_paths_list(MODULES_PATHS)
    if "v4l2loopback" in modules_config.get("modules", []):
        mod.enableVirtualCamera = True

    plugins = _scan_plugins(context)
    if plugins:
        mod.plugins = nix_with_expr(
            "pkgs.obs-studio-plugins", [nix_raw(name) for name in plugins]
        )
        mod.claim(*(f"obs-studio-plugins.{name}" for name in plugins))

    return mod
