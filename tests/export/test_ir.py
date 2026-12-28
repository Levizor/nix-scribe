from typing import Any

import pytest

from nix_scribe.export.expr import nix_annotated, nix_raw
from nix_scribe.export.ir import (
    SystemConfiguration,
    SystemMetadata,
    format_option_path,
    format_segment,
    normalize_literal_segment,
    parse_option_path,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.modules.nixos.boot.loader.grub import Grub
from nix_scribe.modules.nixos.networking.networkmanager import (
    NetworkManager,
    NetworkManagerWifi,
)
from nix_scribe.modules.nixos.users.users import (
    SubGidRange,
    SubUidRange,
    UserEntry,
    Users,
)


def test_parse_and_format_option_path_standard():
    assert parse_option_path("networking.networkmanager.enable") == (
        "networking",
        "networkmanager",
        "enable",
    )
    assert parse_option_path("services.display-manager.enable") == (
        "services",
        "display-manager",
        "enable",
    )
    assert parse_option_path("") == ()
    assert (
        format_option_path(("networking", "networkmanager", "enable"))
        == "networking.networkmanager.enable"
    )


def test_parse_and_format_quoted_and_literal_dotted_segments():
    assert parse_option_path('"127.0.0.1"') == ("127.0.0.1",)
    assert parse_option_path("127.0.0.1") == ("127.0.0.1",)
    assert parse_option_path('networking.hosts."127.0.0.1"') == (
        "networking",
        "hosts",
        "127.0.0.1",
    )
    assert parse_option_path('settings."wifi.powersave"') == (
        "settings",
        "wifi.powersave",
    )
    assert parse_option_path('settings."a\\"b".c') == ("settings", 'a"b', "c")
    assert parse_option_path(".hello") == (".hello",)
    assert parse_option_path("user@domain.com") == ("user@domain.com",)
    assert parse_option_path("a..b") == ("a..b",)
    assert parse_option_path("foo.1bar") == ("foo.1bar",)
    assert parse_option_path("-foo.bar") == ("-foo.bar",)

    assert (
        format_option_path(("networking", "hosts", "127.0.0.1"))
        == 'networking.hosts."127.0.0.1"'
    )
    assert (
        format_option_path(("settings", "connection", "wifi.powersave"))
        == 'settings.connection."wifi.powersave"'
    )
    assert format_segment('key"with"quotes') == '"key\\"with\\"quotes"'
    assert format_segment("key\\backslash") == '"key\\\\backslash"'
    assert format_segment("${interp}") == '"\\${interp}"'
    assert format_segment("line1\nline2\t\r") == '"line1\\nline2\\t\\r"'
    assert parse_option_path(format_segment("a\nb")) == ("a\nb",)
    assert parse_option_path(format_segment("${x}")) == ("${x}",)


def test_normalize_literal_segment():
    assert normalize_literal_segment("wifi.powersave") == "wifi.powersave"
    assert normalize_literal_segment('"wifi.powersave"') == "wifi.powersave"
    assert normalize_literal_segment('"127.0.0.1"') == "127.0.0.1"
    assert normalize_literal_segment('"wifi.powersave"') == "wifi.powersave"


def test_system_configuration_unified_merge_and_partitioning():
    m1 = SystemConfiguration()
    m1.sources["networking.networkmanager"] = "NetworkManager configuration"
    m1.set_option(
        ("networking", "networkmanager", "enable"),
        True,
        source="networking.networkmanager",
    )
    m1.set_option(
        ("networking", "enableIPv6"), True, source="networking.networkmanager"
    )

    m2 = SystemConfiguration()
    m2.sources["networking.firewall"] = "Firewall rules"
    m2.set_option(
        ("networking", "firewall", "enable"), True, source="networking.firewall"
    )
    m2.set_option(("networking", "enableIPv6"), False, source="networking.firewall")

    pkg_log = Asset("packages.log", "audit report")
    m3 = SystemConfiguration()
    m3.sources["environment.system_packages"] = "System packages"
    m3.add_asset(pkg_log, source="environment.system_packages")

    cfg = SystemConfiguration(
        metadata=SystemMetadata(hostname="workstation", system="x86_64-linux"),
    )
    assert cfg.merge(m1) == []
    conflicts = cfg.merge(m2)
    assert cfg.merge(m3) == []

    assert len(conflicts) == 1
    assert conflicts[0].source == "networking.firewall"
    assert conflicts[0].rejected_value is False
    ipv6 = cfg.get(("networking", "enableIPv6"))
    assert ipv6 is not None
    assert ipv6.value is True
    assert ipv6.source == "networking.networkmanager"
    assert ipv6.conflicts == (conflicts[0],)

    by_source = cfg.by_source()
    assert [src for src, _ in by_source] == [
        "networking.networkmanager",
        "networking.firewall",
    ]

    by_cat = cfg.by_category()
    assert list(by_cat.keys()) == ["networking", "environment"]
    assert ("networking", "firewall", "enable") in by_cat["networking"]
    assert pkg_log in by_cat["environment"].all_assets()
    assert bool(by_cat["environment"]) is True

    by_comp = cfg.by_component()
    assert set(by_comp.keys()) == {
        "networking.networkmanager",
        "networking.firewall",
        "environment.system_packages",
    }
    assert pkg_log in by_comp["environment.system_packages"].all_assets()


def test_system_configuration_from_dict_sourceless_and_subtree_merge():
    raw_cfg = SystemConfiguration.from_dict(
        {
            "networking": {
                "hostName": "server-01",
                "networkmanager": {"enable": True},
            },
            "services": {
                "openssh": {"enable": True, "ports": [22]},
            },
        }
    )

    assert raw_cfg.get(("networking", "hostName")).source is None
    assert list(raw_cfg.by_category().keys()) == ["networking", "services"]
    assert set(raw_cfg.by_component().keys()) == {
        "networking.hostName",
        "networking.networkmanager",
        "services.openssh",
    }

    net_sub = raw_cfg.subtree(("networking",))
    assert len(net_sub) == 2
    assert ("services", "openssh", "enable") not in net_sub

    extra = SystemConfiguration.from_dict({"services": {"openssh": {"ports": [2222]}}})
    assert raw_cfg.merge(extra) == []
    assert raw_cfg.get(("services", "openssh", "ports")).value == [22, 2222]


def test_system_configuration_orders_by_category_order_and_groups_late_scanners():
    cfg = SystemConfiguration()
    # Simulate NORMAL phase alphabetical order followed by LATE phase scanners.
    cfg.set_option(
        ("boot", "loader", "grub", "enable"), True, source="boot.loader.grub"
    )
    cfg.set_option(
        ("networking", "networkmanager", "enable"),
        True,
        source="networking.networkmanager",
    )
    cfg.set_option(("system", "stateVersion"), "26.11", source="nix.defaults")
    cfg.set_option(("programs", "git", "enable"), True, source="programs.git")
    cfg.set_option(("services", "openssh", "enable"), True, source="services.openssh")
    cfg.set_option(("custom", "zeta"), True, source="zeta.plugin")
    cfg.set_option(("custom", "alpha"), True, source="alpha.plugin")
    # LATE phase scanners inserted last still land with their own category.
    cfg.set_option(
        ("boot", "kernel", "sysctl", "vm.swappiness"), 10, source="boot.sysctl"
    )
    cfg.set_option(
        ("environment", "systemPackages"), [], source="environment.system_packages"
    )
    cfg.set_option(
        ("networking", "firewall", "enable"), True, source="networking.firewall"
    )

    assert [src for src, _ in cfg.by_source()] == [
        "nix.defaults",
        "boot.loader.grub",
        "boot.sysctl",
        "networking.networkmanager",
        "networking.firewall",
        "services.openssh",
        "programs.git",
        "environment.system_packages",
        "alpha.plugin",
        "zeta.plugin",
    ]
    assert list(cfg.by_category().keys()) == [
        "nix",
        "boot",
        "networking",
        "services",
        "programs",
        "environment",
        "alpha",
        "zeta",
    ]


def test_emit_config_networkmanager_preserves_literal_dotted_keys():
    mod = NetworkManager(
        enable=True,
        dns="dnsmasq",
        wifi=NetworkManagerWifi(powersave=False),
        settings={
            "connection": {
                "wifi.powersave": "3",
                '"wifi.band"': "a",
            }
        },
    )

    cfg = emit_config(mod, source="networking.networkmanager")

    assert cfg.sources == {"networking.networkmanager": "NetworkManager configuration"}
    assert cfg.get(("networking", "networkmanager", "enable")).value is True
    assert cfg.get(("networking", "networkmanager", "dns")).value == "dnsmasq"
    assert cfg.get(("networking", "networkmanager", "wifi", "powersave")).value is False
    assert (
        cfg.get(
            ("networking", "networkmanager", "settings", "connection", "wifi.powersave")
        ).value
        == "3"
    )
    assert (
        cfg.get(
            ("networking", "networkmanager", "settings", "connection", "wifi.band")
        ).value
        == "a"
    )


def test_emit_config_users_inline_nested_args_and_lists():
    users_mod = Users(
        users={
            "alice": UserEntry(
                isNormalUser=True,
                uid=1000,
                shell=nix_raw("pkgs.zsh"),
                authorized_keys=["ssh-ed25519 AAAA"],
                subUidRanges=[SubUidRange(startUid=100000, count=65536)],
                subGidRanges=[SubGidRange(startGid=100000, count=65536)],
            )
        }
    )

    cfg = emit_config(users_mod, source="users.users")

    assert cfg.all_arguments() == frozenset({"pkgs"})
    assert cfg.get(("users", "users", "alice", "isNormalUser")).value is True
    assert cfg.get(("users", "users", "alice", "uid")).value == 1000
    assert cfg.get(("users", "users", "alice", "shell")).value == nix_raw("pkgs.zsh")
    assert cfg.get(("users", "users", "alice", "shell")).arguments == frozenset(
        {"pkgs"}
    )
    assert cfg.get(
        ("users", "users", "alice", "openssh", "authorizedKeys", "keys")
    ).value == ["ssh-ed25519 AAAA"]
    assert cfg.get(("users", "users", "alice", "subUidRanges")).value == [
        {"startUid": 100000, "count": 65536}
    ]


def test_emit_config_preserves_asset_objects():
    asset = Asset("boot-loader-grub-bg.png", b"\x89PNG")
    mod = Grub(enable=True, splashImage=asset)

    cfg = emit_config(mod, source="boot.loader.grub")

    assert asset in cfg.all_assets()
    assert cfg.get(("boot", "loader", "grub", "splashImage")).value is asset


def test_emit_config_root_options_and_comments():
    class Example(NixModule, prefix="services.example"):
        """Example service"""

        enable: bool = option(comment="static comment")
        timeout: int = option("boot.loader.timeout", root=True)
        extra: dict[str, Any] = option()

    mod = Example(
        enable=nix_annotated(True, "dynamic comment"),
        timeout=5,
        extra=nix_annotated({"a.b": 1}, "section note"),
    )

    cfg = emit_config(mod, source="services.example")

    assert (
        cfg.get(("services", "example", "enable")).comment
        == "static comment | dynamic comment"
    )
    assert cfg.get(("boot", "loader", "timeout")).value == 5
    assert cfg.get(("services", "example", "extra", "a.b")).comment == "section note"


def test_emit_config_empty_module_is_falsy_and_noop_on_merge():
    empty = emit_config(NetworkManager(), source="networking.networkmanager")
    assert not empty
    assert empty.sources == {}

    cfg = SystemConfiguration()
    assert cfg.merge(empty) == []
    assert not cfg


def test_arguments_propagate_without_sibling_misattribution():
    class Sub(NixModule):
        a: bool = option()
        b: str = option()

    class Parent(NixModule, prefix="services.parent", arguments={"lib"}):
        sub: Sub = option(arguments={"pkgs"})
        plain: bool = option()

    mod = Parent(sub=Sub(a=True, b="x"), plain=True)
    cfg = emit_config(mod, source="services.parent")

    assert cfg.get(("services", "parent", "sub", "a")).arguments == frozenset(
        {"lib", "pkgs"}
    )
    assert cfg.get(("services", "parent", "sub", "b")).arguments == frozenset(
        {"lib", "pkgs"}
    )
    assert cfg.get(("services", "parent", "plain")).arguments == frozenset({"lib"})

    users_mod = Users(
        users={
            "alice": UserEntry(isNormalUser=True, uid=1000),
            "bob": UserEntry(isNormalUser=True, uid=1001, shell=nix_raw("pkgs.zsh")),
        }
    )
    users_cfg = emit_config(users_mod, source="users.users")

    assert (
        users_cfg.get(("users", "users", "alice", "isNormalUser")).arguments
        == frozenset()
    )
    assert users_cfg.get(("users", "users", "bob", "shell")).arguments == frozenset(
        {"pkgs"}
    )
    assert users_cfg.subtree(("users", "users", "alice")).all_arguments() == frozenset()
    assert users_cfg.subtree(("users", "users", "bob")).all_arguments() == frozenset(
        {"pkgs"}
    )


def test_bool_int_strict_conflict_and_list_dedupe():
    cfg = SystemConfiguration()
    assert cfg.set_option(("a", "flag"), True, source="first") is None
    conflict = cfg.set_option(("a", "flag"), 1, source="second")
    assert conflict is not None
    assert conflict.rejected_value == 1
    assert cfg.get(("a", "flag")).value is True

    cfg.set_option(("a", "items"), [True, False], source="first")
    cfg.set_option(("a", "items"), [1, 0, True], source="second")
    items = cfg.get(("a", "items")).value
    assert len(items) == 4
    assert items[0] is True
    assert items[1] is False
    assert type(items[2]) is int and items[2] == 1
    assert type(items[3]) is int and items[3] == 0


def test_set_option_rejects_empty_path():
    cfg = SystemConfiguration()
    with pytest.raises(ValueError):
        cfg.set_option("", True)
    with pytest.raises(ValueError):
        cfg.set_option((), True)


def test_serialize_value_unwraps_nested_annotated_expr():
    class Item(NixModule):
        name: str = option()

    class Container(NixModule, prefix="services.container"):
        items: list[Any] = option()
        extra: dict[str, Any] = option()

    mod = Container(
        items=[nix_annotated(Item(name="one"), "item note")],
        extra={"k": nix_annotated("v", "val note")},
    )

    assert mod.to_dict() == {
        "items": [{"name": "one"}],
        "extra": {"k": "v"},
    }
    cfg = emit_config(mod, source="services.container")
    assert cfg.get(("services", "container", "items")).value == [{"name": "one"}]
    assert cfg.get(("services", "container", "extra", "k")).value == "v"


def test_deterministic_asset_order_and_subtree_asset_scoping():
    a_z = Asset("z.conf", "z")
    a_a = Asset("a.conf", "a")
    pkg_log = Asset("packages.log", "report")

    grub_mod = Grub(enable=True)
    grub_mod.add_asset(a_z)
    grub_mod.add_asset(a_a)
    grub_cfg = emit_config(grub_mod, source="boot.loader.grub")
    grub_cfg.set_option(("networking", "hostName"), "box", source="boot.loader.grub")

    pkg_cfg = SystemConfiguration()
    pkg_cfg.sources["environment.system_packages"] = "System packages"
    pkg_cfg.add_asset(pkg_log, source="environment.system_packages")

    cfg = SystemConfiguration()
    cfg.merge(grub_cfg)
    cfg.merge(pkg_cfg)

    assert cfg.all_assets() == [a_a, a_z, pkg_log]
    assert cfg.subtree(("environment",)).all_assets() == [pkg_log]
    assert cfg.subtree(("networking",)).all_assets() == []
    assert cfg.subtree(("boot", "loader", "grub")).all_assets() == [a_a, a_z]


def test_format_segment_quotes_nix_keywords():
    from nix_scribe.export.ir import format_segment

    for kw in (
        "assert",
        "else",
        "if",
        "in",
        "inherit",
        "let",
        "or",
        "rec",
        "then",
        "with",
    ):
        assert format_segment(kw) == f'"{kw}"'
    assert format_segment("enable") == "enable"
