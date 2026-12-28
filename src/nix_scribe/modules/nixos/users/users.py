from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class SubUidRange(NixModule):
    startUid: int = option()
    count: int = option(nix_default=1)


class SubGidRange(NixModule):
    startGid: int = option()
    count: int = option(nix_default=1)


class UserEntry(NixModule):
    isNormalUser: bool = option(nix_default=False)
    uid: int = option()
    description: str = option(nix_default="")
    home: str = option(nix_default="/var/empty")
    group: str = option(nix_default="")
    extraGroups: list[str] = option()
    hashedPassword: str = option(secret=True)
    expires: str = option()
    shell: Any = option(arguments={"pkgs"})
    authorized_keys: list[str] = option("openssh.authorizedKeys.keys")
    subUidRanges: list[SubUidRange] = option()
    subGidRanges: list[SubGidRange] = option()


class Users(NixModule, prefix="users.users"):
    """User accounts and subordinate ID ranges"""

    users: dict[str, UserEntry] = option(inline=True)
