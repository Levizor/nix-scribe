"""Scan normal (non-system) groups from ``/etc/group``."""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.group import parse_group
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.users.groups import GroupEntry, Groups

groups = Scanner("users.groups")

IGNORED_GROUPS = frozenset({"nogroup", "nobody", "nixbld"})


@groups.scanner()
def scan(context: SystemContext) -> Groups | None:
    content = context.read_optional_file("/etc/group")
    if content is None:
        return None

    mod = Groups()
    for group_name, entry in parse_group(content).items():
        gid = entry["gid"]
        if gid < 1000 or gid == 65534 or group_name in IGNORED_GROUPS:
            continue
        mod.groups[group_name] = GroupEntry(gid=gid, members=entry["members"])

    return mod if mod.groups else None
