from dataclasses import dataclass
from typing import Any

import pytest

from nix_scribe.export import (
    NixRenderer,
    SystemConfiguration,
    nix_annotated,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.claims import Claim, PackageClaim
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import (
    NixModule,
    OptionMetadata,
    get_option_metadata,
    is_configured,
    option,
)


class GitLfs(NixModule, claims={"git-lfs"}):
    enable: bool = option()
    enablePureSSHTransfer: bool = option()


class Git(NixModule, claims={"git"}, prefix="programs.git"):
    enable: bool = option()
    prompt_enable: bool = option("prompt.enable")
    config: dict[str, Any] = option()
    lfs: GitLfs | None = None


class Sudo(NixModule, claims={"sudo"}, prefix="security.sudo"):
    enable: bool = option()
    execWheelOnly: bool = option()
    wheelNeedsPassword: bool = option(
        comment="Allow wheel members to run sudo without password",
    )
    keepTerminfo: bool = option()
    extraConfig: str = option()


class UserEntry(NixModule):
    uid: int
    isNormalUser: bool = option()
    description: str = option()
    home: str | None = None
    group: str = option()
    extraGroups: list[str] = option()
    shell: Any = None


class Users(NixModule, prefix="users.users"):
    users: dict[str, UserEntry] = option(inline=True)
    bash_enable: bool = option(
        "programs.bash.enable",
        root=True,
        arguments={"pkgs"},
    )
    zsh_enable: bool = option(
        "programs.zsh.enable",
        root=True,
        arguments={"pkgs"},
    )


def test_nix_module_defaults_and_omission():
    sudo = Sudo(enable=True)
    assert {f.name: v for f, v in sudo.configured_fields()} == {"enable": True}

    sudo_custom = Sudo(
        enable=True,
        execWheelOnly=True,
        wheelNeedsPassword=False,
        extraConfig="Defaults timestamp_timeout=15",
    )
    assert {f.name: v for f, v in sudo_custom.configured_fields()} == {
        "enable": True,
        "execWheelOnly": True,
        "wheelNeedsPassword": False,
        "extraConfig": "Defaults timestamp_timeout=15",
    }


def test_nix_module_nested_and_claims():
    git_basic = Git(enable=True)
    assert git_basic.resolve_claims() == {"git"}
    assert {f.name: v for f, v in git_basic.configured_fields()} == {"enable": True}

    git_full = Git(
        enable=True,
        prompt_enable=True,
        config={"user": {"name": "Alice"}},
        lfs=GitLfs(enable=True, enablePureSSHTransfer=True),
    )
    assert git_full.resolve_claims() == {"git", "git-lfs"}
    cfg = git_full.to_config(source="programs.git")
    assert cfg.get(("programs", "git", "enable")).value is True
    assert cfg.get(("programs", "git", "prompt", "enable")).value is True
    assert cfg.get(("programs", "git", "config", "user", "name")).value == "Alice"
    assert cfg.get(("programs", "git", "lfs", "enable")).value is True
    assert cfg.get(("programs", "git", "lfs", "enablePureSSHTransfer")).value is True


def test_nix_module_field_level_claims():
    class Networking(NixModule, prefix="networking"):
        hostName: str | None = None
        useDHCP: bool = option(claims={"dhcpcd"})

    net_inactive = Networking(hostName="nixos")
    assert net_inactive.resolve_claims() == set()

    net_dhcp = Networking(hostName="nixos", useDHCP=True)
    assert net_dhcp.resolve_claims() == {"dhcpcd"}

    net_dhcp.claim("iproute2")
    assert net_dhcp.resolve_claims() == {"dhcpcd", "iproute2"}


def test_nix_module_omitted_option_omits_claims_and_arguments():
    class FeatureModule(NixModule, prefix="programs.feature"):
        enable: bool = option()
        extra_tool: bool = option(arguments={"pkgs"}, claims={"extra-tool"})

    # When option is unconfigured / omitted
    mod_omitted = FeatureModule(enable=True)
    cfg_omitted = mod_omitted.to_config()

    assert ("programs", "feature", "extra_tool") not in cfg_omitted
    assert cfg_omitted.all_arguments() == frozenset()
    assert mod_omitted.resolve_claims() == set()

    # When option is configured / active
    mod_active = FeatureModule(enable=True, extra_tool=True)
    cfg_active = mod_active.to_config()

    assert cfg_active.get(("programs", "feature", "extra_tool")).value is True
    assert cfg_active.all_arguments() == frozenset({"pkgs"})
    assert mod_active.resolve_claims() == {"extra-tool"}

    # When option is explicitly configured to False (active, not omitted)
    mod_false = FeatureModule(enable=True, extra_tool=False)
    active_names = [f.name for f, _ in mod_false.configured_fields()]
    assert "extra_tool" in active_names
    assert mod_false.resolve_claims() == set()


def test_nix_module_assets_and_arguments():
    class Grub(NixModule, claims={"grub2"}, prefix="boot.loader.grub"):
        enable: bool = option()
        splashImage: Asset | None = None

    splash = Asset("grub-splash.png", b"PNGDATA")
    grub = Grub(enable=True, splashImage=splash)
    grub.add_asset(splash)
    grub.add_argument("pkgs")

    assert grub.resolve_assets() == {splash}

    cfg = grub.to_config(
        source="boot.loader.grub",
        description="GRUB boot loader configuration.",
    )
    assert isinstance(cfg, SystemConfiguration)
    assert cfg.sources == {"boot.loader.grub": "GRUB boot loader configuration."}
    assert cfg.all_arguments() == frozenset({"pkgs"})
    assert cfg.get(("boot", "loader", "grub", "splashImage")).value == splash


def test_nix_module_inline_map_and_root_options():
    mod = Users(
        users={
            "alice": UserEntry(
                uid=1000,
                isNormalUser=True,
                description="Alice",
                home="/home/alice",
                group="alice",
                extraGroups=["wheel"],
                shell=nix_raw("pkgs.bash"),
            )
        },
        bash_enable=True,
    )

    cfg = mod.to_config(
        source="users.users",
        description="User accounts",
    )
    assert cfg.all_arguments() == frozenset({"pkgs"})

    assert ("users", "users", "alice", "uid") in cfg
    assert ("programs", "bash", "enable") in cfg
    assert ("programs", "zsh", "enable") not in cfg
    assert cfg.get(("users", "users", "alice", "uid")).value == 1000
    assert cfg.get(("users", "users", "alice", "isNormalUser")).value is True
    assert cfg.get(("programs", "bash", "enable")).value is True


def test_nix_module_comments_and_renderer():
    sudo = Sudo(
        enable=True,
        wheelNeedsPassword=nix_annotated(
            False, "Detected in /etc/sudoers.d/wheel", inline=False
        ),
    )
    cfg = sudo.to_config(
        source="security.sudo",
        description="Sudo Configuration",
    )

    rendered = NixRenderer().render_configuration(cfg)

    assert "# --- sudo: Sudo Configuration ---" in rendered
    assert "enable = true;" in rendered
    assert (
        "# Allow wheel members to run sudo without password | Detected in /etc/sudoers.d/wheel"
        in rendered
    )
    assert "wheelNeedsPassword = false;" in rendered


def test_mutable_default_isolation():
    u1 = UserEntry(uid=1000)
    u2 = UserEntry(uid=1001)

    assert u1.extraGroups == []
    assert u2.extraGroups == []
    assert u1.extraGroups is not u2.extraGroups

    u1.extraGroups.append("wheel")
    assert u1.extraGroups == ["wheel"]
    assert u2.extraGroups == []


def test_nix_module_subclass_inheritance():
    class BaseService(NixModule, claims={"base-daemon"}, arguments={"pkgs"}):
        enable: bool = option()

    class ExtendedService(BaseService, claims={"extra-tool"}, arguments={"lib"}):
        port: int = option()

    svc = ExtendedService(enable=True, port=9090)
    assert svc.resolve_claims() == {"base-daemon", "extra-tool"}
    cfg = svc.to_config(source="services.svc")
    assert cfg.all_arguments() == frozenset({"pkgs", "lib"})


def test_nix_module_nested_submodule_root_options():
    class Key(NixModule):
        key_id: str
        root_flag: bool = option(
            "security.globalFlag",
            root=True,
            arguments={"pkgs"},
        )

    class Auth(NixModule, prefix="services.auth"):
        enable: bool = True
        key: Key | None = None

    auth = Auth(enable=True, key=Key(key_id="k1", root_flag=True))
    cfg = auth.to_config()

    assert cfg.all_arguments() == frozenset({"pkgs"})
    assert ("security", "globalFlag") in cfg
    assert cfg.get(("security", "globalFlag")).value is True
    assert cfg.get(("services", "auth", "key", "key_id")).value == "k1"


def test_nix_module_sets_and_tuples_serialization():
    class GroupPolicy(NixModule, prefix="security.policy"):
        allowed_users: set[str] = option()
        dimensions: tuple[int, ...] = option()

    policy = GroupPolicy(
        allowed_users={"alice", "bob"},
        dimensions=(1920, 1080),
    )
    cfg = policy.to_config(source="security.policy")
    users = cfg.get(("security", "policy", "allowed_users")).value
    assert isinstance(users, list)
    assert set(users) == {"alice", "bob"}
    assert cfg.get(("security", "policy", "dimensions")).value == [1920, 1080]


def test_nix_module_int_and_bool_type_safety():
    class Numeric(NixModule, prefix="metrics"):
        zero_val: int = option()
        false_val: bool = option()
        flag: bool = option()

    empty = Numeric()
    assert empty.configured_fields() == []

    populated = Numeric(zero_val=0, false_val=False, flag=True)
    assert {f.name: v for f, v in populated.configured_fields()} == {
        "zero_val": 0,
        "false_val": False,
        "flag": True,
    }


def test_nix_module_option_metadata_and_helper():
    class Example(NixModule):
        flag: bool = option(
            "boot.test",
            comment="Static comment",
            claims={"test-pkg"},
            arguments={"pkgs"},
        )

    f = Example()._fields[0]
    meta = get_option_metadata(f)
    assert isinstance(meta, OptionMetadata)
    assert meta.path == "boot.test"
    assert meta.comment == "Static comment"
    assert meta.claims == {"test-pkg"}
    assert meta.arguments == {"pkgs"}


def test_nix_module_docstring_fallback_for_config():
    class DocstringService(NixModule, prefix="services.doc"):
        """Service description from docstring.

        Longer description that should be ignored for header.
        """

        enable: bool = option()

    svc = DocstringService(enable=True)
    cfg = emit_config(svc)
    assert cfg.sources == {"services.doc": "Service description from docstring."}
    assert ("services", "doc", "enable") in cfg

    custom_cfg = emit_config(
        svc, source="services.custom-doc", description="Explicit override"
    )
    assert custom_cfg.sources == {"services.custom-doc": "Explicit override"}


def test_nix_module_fields_property():
    class TestFields(NixModule):
        foo: str = "bar"
        count: int = 42

    mod = TestFields()
    f_names = [f.name for f in mod._fields]
    assert f_names == ["foo", "count"]


def test_nix_module_inferred_defaults_from_type_annotations():
    class Inferred(NixModule, prefix="test.inferred"):
        flag: bool = option()
        text: str = option()
        items: list[str] = option()
        mapping: dict[str, int] = option()
        tags: set[str] = option()
        nullable_text: str | None = option()
        nullable_list: list[str] | None = option()

    mod = Inferred()
    assert mod.flag is None
    assert mod.text is None
    assert mod.items == []
    assert mod.mapping == {}
    assert mod.tags == set()
    assert mod.nullable_text is None
    assert mod.nullable_list is None
    assert mod.configured_fields() == []

    # Ensure mutable defaults are isolated per instance
    mod.items.append("a")
    assert Inferred().items == []


def test_is_configured_helper():
    class Sample(NixModule):
        unconfigured_none: str = option()
        unconfigured_list: list[str] = option()
        unconfigured_dict: dict[str, int] = option()
        unconfigured_set: set[str] = option()
        configured_false: bool = option()
        configured_true: bool = option()
        configured_zero: int = option()
        configured_empty_str: str = option()
        configured_text: str = option()

    sample = Sample(
        configured_false=False,
        configured_true=True,
        configured_zero=0,
        configured_empty_str="",
        configured_text="active",
    )

    fields_by_name = {f.name: f for f in sample._fields}

    assert is_configured(fields_by_name["unconfigured_none"], sample) is False
    assert is_configured(fields_by_name["unconfigured_list"], sample) is False
    assert is_configured(fields_by_name["unconfigured_dict"], sample) is False
    assert is_configured(fields_by_name["unconfigured_set"], sample) is False

    assert sample.is_configured("unconfigured_none") is False
    assert sample.is_configured("unconfigured_list") is False

    assert is_configured(fields_by_name["configured_false"], sample) is True
    assert is_configured(fields_by_name["configured_true"], sample) is True
    assert is_configured(fields_by_name["configured_zero"], sample) is True
    assert is_configured(fields_by_name["configured_empty_str"], sample) is True
    assert is_configured(fields_by_name["configured_text"], sample) is True

    assert sample.is_configured("configured_false") is True
    assert sample.is_configured("configured_zero") is True


def test_nix_module_mixed_package_and_resource_claims():
    @dataclass(frozen=True, slots=True)
    class FakePortClaim(Claim):
        proto: str
        port: int

    class Sub(NixModule, claims={FakePortClaim("udp", 5353), "sub-pkg"}):
        enable: bool = option()

    class Parent(NixModule, prefix="services.demo", claims={"demo-pkg"}):
        enable: bool = option()
        explicit_pkg: bool = option(claims={PackageClaim("explicit-pkg")})
        extra_port: bool = option(claims={FakePortClaim("tcp", 8080)})
        sub: Sub = option()

    mod = Parent(enable=True, explicit_pkg=True, extra_port=True, sub=Sub(enable=True))
    runtime_claim = FakePortClaim("tcp", 9000)
    mod.claim(runtime_claim, "runtime-pkg")

    assert mod.resolve_package_claims() == {
        "demo-pkg",
        "explicit-pkg",
        "sub-pkg",
        "runtime-pkg",
    }
    assert mod.resolve_typed_claims() == {
        PackageClaim("demo-pkg"),
        PackageClaim("explicit-pkg"),
        PackageClaim("sub-pkg"),
        PackageClaim("runtime-pkg"),
        FakePortClaim("tcp", 8080),
        FakePortClaim("udp", 5353),
        runtime_claim,
    }
    assert mod.resolve_claims() == {
        "demo-pkg",
        "sub-pkg",
        "runtime-pkg",
        PackageClaim("explicit-pkg"),
        FakePortClaim("tcp", 8080),
        FakePortClaim("udp", 5353),
        runtime_claim,
    }


def test_nix_module_freeze_is_deep_and_idempotent():
    class Child(NixModule, claims={"child-pkg"}):
        enable: bool = option()
        tags: list[str] = option()

    dict_asset = Asset("nested.conf", "key=value\n")

    class Parent(NixModule, prefix="services.frozen", claims={"parent-pkg"}):
        enable: bool = option()
        items: list[str] = option()
        flags: set[str] = option()
        mapping: dict[str, Any] = option()
        child: Child = option()
        annotated: Any = option()
        expr: Any = option()

    mod = Parent(
        enable=True,
        items=["a", "b"],
        flags={"x"},
        mapping={"nested": ["v"], "file": dict_asset},
        child=Child(enable=True, tags=["t1"]),
        annotated=nix_annotated(["p"], "comment"),
        expr=nix_with_expr("pkgs", nix_call("mkCfg", {"a": 1})),
    )

    assert mod.is_frozen is False
    frozen = mod.freeze()
    assert frozen is mod
    assert mod.is_frozen is True
    assert mod.freeze() is mod

    with pytest.raises(AttributeError, match="read-only"):
        mod.enable = False
    with pytest.raises(AttributeError, match="read-only"):
        del mod.enable
    with pytest.raises(AttributeError, match="read-only"):
        mod.claim("extra")
    with pytest.raises(AttributeError, match="read-only"):
        mod.add_asset(Asset("a.txt", "content"))
    with pytest.raises(AttributeError, match="read-only"):
        mod.add_argument("pkgs")
    with pytest.raises(AttributeError, match="read-only"):
        mod.child.enable = False

    assert isinstance(mod.items, tuple)
    assert isinstance(mod.flags, frozenset)
    assert isinstance(mod.child.tags, tuple)
    assert isinstance(mod.annotated.value, tuple)
    with pytest.raises(TypeError):
        mod.mapping["new"] = 1  # type: ignore[index]
    assert isinstance(mod.mapping["nested"], tuple)

    assert mod.resolve_package_claims() == {"parent-pkg", "child-pkg"}
    assert dict_asset in mod.resolve_assets()

    cfg = mod.to_config(source="services.frozen")
    assert cfg.get(("services", "frozen", "enable")).value is True
    assert dict_asset in cfg.all_assets()
    rendered = NixRenderer().render_configuration(cfg)
    assert "a = 1;" in rendered


def test_nested_annotated_expr_and_dotted_list_module():
    class Entry(NixModule):
        nested_opt: bool = option("a.b")

    class Holder(NixModule, prefix="services.holder"):
        flag: bool = option()
        entries: list[Entry] = option()

    mod = Holder(
        flag=nix_annotated(nix_annotated(True, "inner"), "outer"),
        entries=[Entry(nested_opt=True)],
    )
    assert mod.is_configured("flag") is True
    cfg = mod.to_config(source="services.holder")
    rec = cfg.get(("services", "holder", "flag"))
    assert rec.value is True
    assert rec.comment == "outer | inner"
    assert cfg.get(("services", "holder", "entries")).value == [{"a": {"b": True}}]
