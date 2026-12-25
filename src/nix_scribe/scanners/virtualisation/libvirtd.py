"""Scan libvirt daemon state and related QEMU/guest/NSS/D-Bus configuration.

Detects monolithic (`libvirtd.{service,socket}` on Ubuntu/Arch) and modular
(`virtqemud.{service,socket}` on Fedora/Arch) activation, then maps structured
settings from `libvirt-guests`, `qemu.conf`, `network.conf`, `bridge.conf`,
`nsswitch.conf`, `swtpm`, `virtiofsd`, and `libvirt-dbus`. Skips raw splicing
of `libvirtd.conf` / `qemu.conf` because NixOS manages auth and namespaces.
"""

from functools import partial

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.libvirt import parse_qemu_bridge_conf
from nix_scribe.lib.parsers.nsswitch import parse_nsswitch
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.virtualisation.libvirtd import Libvirtd, LibvirtdQemu

libvirtd = Scanner("virtualisation.libvirtd", phase=ScannerPhase.NORMAL)

DAEMON_UNITS = (
    "libvirtd.service",
    "libvirtd.socket",
    "virtqemud.service",
    "virtqemud.socket",
)
GUESTS_CONFIG_PATHS = [
    "/etc/default/libvirt-guests",
    "/etc/sysconfig/libvirt-guests",
]
QEMU_CONF_PATH = "/etc/libvirt/qemu.conf"
NETWORK_CONF_PATH = "/etc/libvirt/network.conf"
BRIDGE_CONF_PATH = "/etc/qemu/bridge.conf"
NSSWITCH_PATH = "/etc/nsswitch.conf"
VHOST_USER_DIR = "/usr/share/qemu/vhost-user"
VIRTIOFSD_PATHS = (
    "/usr/libexec/virtiofsd",
    "/usr/lib/virtiofsd",
    "/usr/lib/qemu/virtiofsd",
)

VALID_ON_BOOT = frozenset({"start", "ignore"})
VALID_ON_SHUTDOWN = frozenset({"shutdown", "suspend"})
VALID_FIREWALL_BACKENDS = frozenset({"iptables", "nftables"})
ROOT_USER_VALUES = frozenset({"root", "0", "+0"})


def _parse_uint(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value.strip())
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _has_virtiofsd(context: SystemContext) -> bool:
    for filename in context.list_files(VHOST_USER_DIR):
        if filename.endswith(".json") and "virtiofsd" in filename:
            return True
    if any(context.is_file(path) for path in VIRTIOFSD_PATHS):
        return True
    return context.find_executable_path("virtiofsd") is not None


@libvirtd.scanner()
def scan(context: SystemContext) -> Libvirtd | None:
    if not any(context.systemctl.is_enabled(unit) for unit in DAEMON_UNITS):
        return None

    mod = Libvirtd(enable=True)

    guests = ConfigReader(
        context, parse_kv, normalize=False
    ).read_merge_configs_from_paths_list(GUESTS_CONFIG_PATHS)
    on_boot = guests.get("ON_BOOT")
    if isinstance(on_boot, str) and on_boot in VALID_ON_BOOT:
        mod.onBoot = on_boot
    on_shutdown = guests.get("ON_SHUTDOWN")
    if isinstance(on_shutdown, str) and on_shutdown in VALID_ON_SHUTDOWN:
        mod.onShutdown = on_shutdown
    parallel_shutdown = _parse_uint(guests.get("PARALLEL_SHUTDOWN"))
    if parallel_shutdown is not None:
        mod.parallelShutdown = parallel_shutdown
    shutdown_timeout = _parse_uint(guests.get("SHUTDOWN_TIMEOUT"))
    if shutdown_timeout is not None:
        mod.shutdownTimeout = shutdown_timeout
    start_delay = _parse_uint(guests.get("START_DELAY"))
    if start_delay is not None:
        mod.startDelay = start_delay

    if context.is_file(BRIDGE_CONF_PATH):
        bridge_conf = ConfigReader(
            context, parse_qemu_bridge_conf, normalize=False
        ).read_config(BRIDGE_CONF_PATH)
        allowed = list(dict.fromkeys(bridge_conf.get("allow", [])))
        if allowed:
            mod.allowedBridges = allowed

    libvirt_reader = ConfigReader(
        context, partial(parse_kv, strip_inline_comments=True), normalize=False
    )

    if context.is_file(NETWORK_CONF_PATH):
        network_conf = libvirt_reader.read_config(NETWORK_CONF_PATH)
        backend = network_conf.get("firewall_backend")
        if isinstance(backend, str) and backend in VALID_FIREWALL_BACKENDS:
            mod.firewallBackend = backend

    qemu = LibvirtdQemu()
    has_qemu = False
    if context.is_file(QEMU_CONF_PATH):
        qemu_conf = libvirt_reader.read_config(QEMU_CONF_PATH)
        user = qemu_conf.get("user")
        if isinstance(user, str) and user.strip():
            # NixOS defaults qemu.runAsRoot = true; any non-root user maps to qemu-libvirtd.
            qemu.runAsRoot = user.strip() in ROOT_USER_VALUES
            has_qemu = True

    if context.find_executable_path("swtpm"):
        qemu.swtpm_enable = True
        has_qemu = True

    if _has_virtiofsd(context):
        qemu.vhostUserPackages = nix_with_expr("pkgs", [nix_raw("virtiofsd")])
        mod.claim("virtiofsd")
        has_qemu = True

    if has_qemu:
        mod.qemu = qemu

    if context.is_file(NSSWITCH_PATH):
        nss = ConfigReader(context, parse_nsswitch, normalize=False).read_config(
            NSSWITCH_PATH
        )
        hosts = nss.get("hosts", [])
        if "libvirt" in hosts:
            mod.nss_enable = True
        if "libvirt_guest" in hosts:
            mod.nss_enableGuest = True

    if context.find_executable_path("libvirt-dbus"):
        mod.dbus_enable = True

    return mod
