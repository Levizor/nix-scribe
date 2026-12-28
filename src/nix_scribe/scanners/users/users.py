"""Scan normal user accounts from ``/etc/passwd``, ``/etc/shadow``, ``/etc/group``, and subid files."""

from nix_scribe.export import nix_annotated, nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.group import parse_group
from nix_scribe.lib.parsers.passwd import parse_passwd, parse_shadow, parse_subid
from nix_scribe.lib.parsers.text import parse_lines
from nix_scribe.lib.scanner import Scanner
from nix_scribe.modules.nixos.users.users import (
    SubGidRange,
    SubUidRange,
    UserEntry,
    Users,
)

users_module = Scanner("users.users")

SHADOW_HASH_WARNING = "Warning: password hash from /etc/shadow; do not commit publicly"
LOCKED_PASSWORDS = frozenset({"!", "*", "!!", ""})
KNOWN_SHELLS = ("bash", "zsh", "fish")


def _is_normal_user(name: str, uid: int) -> bool:
    return uid >= 1000 and uid != 65534 and name != "nobody" and "nixbld" not in name


def _group_maps(content: str) -> tuple[dict[int, str], dict[str, list[str]]]:
    gid_map: dict[int, str] = {}
    secondary_map: dict[str, list[str]] = {}
    for group_name, entry in parse_group(content).items():
        gid_map[entry["gid"]] = group_name
        for member in entry["members"]:
            secondary_map.setdefault(member, []).append(group_name)
    return gid_map, secondary_map


def _is_default_subid_ranges(ranges: list[tuple[int, int]]) -> bool:
    # useradd allocates a 65536-ID range starting at >=100000 by default across distros;
    # NixOS handles this via autoSubUidGidRange = mkDefault true when subUidRanges/subGidRanges are omitted.
    return len(ranges) == 1 and ranges[0][0] >= 100000 and ranges[0][1] == 65536


def _read_subid_map(
    context: SystemContext, path: str
) -> dict[str, list[tuple[int, int]]]:
    content = context.read_optional_file(path)
    if content is None:
        return {}
    by_user: dict[str, list[tuple[int, int]]] = {}
    for entry in parse_subid(content):
        by_user.setdefault(entry.name, []).append((entry.start, entry.count))
    return by_user


def _shell_package(shell_path: str):
    for name in KNOWN_SHELLS:
        if name in shell_path:
            return nix_raw(f"pkgs.{name}")
    return None


@users_module.scanner()
def scan(context: SystemContext) -> Users | None:
    passwd_content = context.read_optional_file("/etc/passwd")
    if passwd_content is None:
        return None
    normal_users = [
        entry
        for entry in parse_passwd(passwd_content)
        if _is_normal_user(entry.name, entry.uid)
    ]
    if not normal_users:
        return None

    shadow_content = context.read_optional_file("/etc/shadow")
    shadow_map = parse_shadow(shadow_content) if shadow_content is not None else {}

    group_content = context.read_optional_file("/etc/group")
    gid_map, secondary_map = (
        _group_maps(group_content) if group_content is not None else ({}, {})
    )

    subuid_map = _read_subid_map(context, "/etc/subuid")
    subgid_map = _read_subid_map(context, "/etc/subgid")

    mod = Users()
    for user in normal_users:
        primary_group = gid_map.get(user.gid, "users")
        extras = [g for g in secondary_map.get(user.name, []) if g != primary_group]

        shadow = shadow_map.get(user.name)
        hashed_pw = (
            nix_annotated(shadow.password, comment=SHADOW_HASH_WARNING)
            if shadow is not None and shadow.password not in LOCKED_PASSWORDS
            else None
        )
        expires = shadow.expires if shadow is not None else None

        # Intentional /home exception: authorized_keys maps directly to the NixOS
        # per-user option users.users.<name>.openssh.authorizedKeys.keys.
        ssh_content = context.read_optional_file(f"{user.home}/.ssh/authorized_keys")
        auth_keys = parse_lines(ssh_content) if ssh_content is not None else []

        raw_subuids = subuid_map.get(user.name, [])
        raw_subgids = subgid_map.get(user.name, [])
        sub_uid_ranges = (
            [SubUidRange(startUid=start, count=count) for start, count in raw_subuids]
            if raw_subuids and not _is_default_subid_ranges(raw_subuids)
            else []
        )
        sub_gid_ranges = (
            [SubGidRange(startGid=start, count=count) for start, count in raw_subgids]
            if raw_subgids and not _is_default_subid_ranges(raw_subgids)
            else []
        )

        mod.users[user.name] = UserEntry(
            isNormalUser=True,
            uid=user.uid,
            description=user.gecos.split(",")[0].strip() or None,
            home=user.home,
            group=primary_group,
            extraGroups=extras,
            hashedPassword=hashed_pw,
            expires=expires,
            shell=_shell_package(user.shell),
            authorized_keys=auth_keys,
            subUidRanges=sub_uid_ranges,
            subGidRanges=sub_gid_ranges,
        )

    return mod
