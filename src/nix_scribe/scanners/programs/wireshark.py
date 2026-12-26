"""Detect Wireshark/tshark installation, dumpcap capture access, and usbmon udev rules.

Checks for `wireshark` (GUI: Ubuntu `wireshark`, Fedora `wireshark`, Arch
`wireshark-qt`), `tshark`, and `dumpcap` (CLI: Ubuntu `wireshark-common`/`tshark`,
Fedora/Arch `wireshark-cli`). Because `SystemContext` does not inspect
`security.capability` extended attributes, `dumpcap.enable` is inferred from
`dumpcap` presence together with the `wireshark` group in `/etc/group` (created
automatically on Fedora/Arch and via `dpkg-reconfigure wireshark-common` on Ubuntu)
or a setuid bit on `dumpcap`. `usbmon.enable` checks shadowed udev rules granting
the `wireshark` group access to the `usbmon` subsystem.
"""

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import COMMON_TARGET_BINARIES_PATHS, SystemContext
from nix_scribe.lib.parsers.group import parse_group
from nix_scribe.lib.parsers.parser import ConfigReader, collect_shadowed_files
from nix_scribe.lib.parsers.udev import parse_udev_rule_tokens, parse_udev_rules
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.wireshark import Wireshark

wireshark = Scanner("programs.wireshark")

GUI_BINARY = "wireshark"
CLI_BINARY = "tshark"
DUMPCAP_BINARY = "dumpcap"
GROUP_FILE = "/etc/group"
WIRESHARK_GROUP = "wireshark"
UDEV_RULES_DIRS = [
    "/etc/udev/rules.d",
    "/usr/lib/udev/rules.d",
    "/lib/udev/rules.d",
]


def _has_wireshark_group(context: SystemContext) -> bool:
    if not context.is_file(GROUP_FILE):
        return False
    groups = ConfigReader(context, parse_group, normalize=False).read_config(GROUP_FILE)
    return WIRESHARK_GROUP in groups


def _is_dumpcap_setuid(context: SystemContext) -> bool:
    return any(
        context.is_setuid(f"{bin_dir}/{DUMPCAP_BINARY}")
        for bin_dir in COMMON_TARGET_BINARIES_PATHS
    )


def _matches_usbmon_wireshark_rule(rule: str) -> bool:
    tokens = parse_udev_rule_tokens(rule)
    has_usbmon = any(
        key == "SUBSYSTEM" and op == "==" and value == "usbmon"
        for key, op, value in tokens
    )
    has_wireshark_group = any(
        key == "GROUP" and op in ("=", ":=") and value == WIRESHARK_GROUP
        for key, op, value in tokens
    )
    return has_usbmon and has_wireshark_group


def _has_usbmon_udev_rule(context: SystemContext) -> bool:
    rule_files = collect_shadowed_files(context, UDEV_RULES_DIRS, suffix=".rules")
    if not rule_files:
        return False

    reader = ConfigReader(context, parse_udev_rules, normalize=False)
    for path in rule_files:
        parsed = reader.read_config(path)
        for rule in parsed.get("rules", []):
            if _matches_usbmon_wireshark_rule(rule):
                return True
    return False


@wireshark.scanner()
def scan(context: SystemContext) -> Wireshark | None:
    has_gui = context.find_executable_path(GUI_BINARY) is not None
    has_cli = context.find_executable_path(CLI_BINARY) is not None
    has_dumpcap = context.find_executable_path(DUMPCAP_BINARY) is not None
    if not has_gui and not has_cli and not has_dumpcap:
        return None

    mod = Wireshark(enable=True)
    # NixOS defaults package to pkgs.wireshark-cli; emit pkgs.wireshark when GUI is installed.
    if has_gui:
        mod.package = nix_raw("pkgs.wireshark")
        mod.claim("wireshark")

    mod.dumpcap_enable = has_dumpcap and (
        _has_wireshark_group(context) or _is_dumpcap_setuid(context)
    )
    mod.usbmon_enable = _has_usbmon_udev_rule(context)
    return mod
