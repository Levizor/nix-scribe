from dataclasses import dataclass
from typing import Any

from nix_scribe_tools.introspection import discover_contracts, inspect_contract
from nix_scribe_tools.nixpkgs_data import (
    NixpkgsOptionsIndex,
    NixpkgsPackagesIndex,
    normalize_nix_package_set,
)

from nix_scribe.lib.claims import Claim, PackageClaim
from nix_scribe.lib.nix_module import NixModule, option


def test_inspect_contract_flat_and_nested() -> None:
    class Child(NixModule, claims={"child-pkg"}):
        enabled: bool = option("enable", nix_default=False)

    class Parent(NixModule, prefix="programs.demo", claims={"demo-pkg"}):
        enable: bool = option(nix_default=True)
        custom_path: str = option("nested.key", claims={"extra-pkg"}, nix_default="us")
        root_opt: bool = option("services.demo.enable", root=True, nix_default=False)
        settings: dict[str, Any] = option(
            nix_default={"app.conf": {"defaults": {"mode": "fast"}}}
        )
        child: Child = option()

    spec = inspect_contract(Parent)
    assert spec.prefix == "programs.demo"
    assert spec.option_paths == [
        "programs.demo.enable",
        "programs.demo.nested.key",
        "services.demo.enable",
        "programs.demo.settings",
        "programs.demo.child.enable",
    ]
    assert spec.package_claims == {"demo-pkg", "extra-pkg", "child-pkg"}
    assert spec.option_defaults == {
        "programs.demo.enable": True,
        "programs.demo.nested.key": "us",
        "services.demo.enable": False,
        'programs.demo.settings."app.conf".defaults.mode': "fast",
        "programs.demo.child.enable": False,
    }


def test_inspect_contract_collections_and_inline() -> None:
    class SubRange(NixModule):
        startUid: int = option()
        count: int = option()

    class Entry(NixModule):
        uid: int = option()
        ranges: list[SubRange] = option()

    class Container(NixModule, prefix="users.users"):
        entries: dict[str, Entry] = option(inline=True)

    spec = inspect_contract(Container)
    assert spec.option_paths == [
        "users.users.<name>.uid",
        "users.users.<name>.ranges.*.startUid",
        "users.users.<name>.ranges.*.count",
    ]


def test_inspect_contract_dict_non_inline() -> None:
    class ServiceEntry(NixModule):
        enable: bool = option()

    class PamLike(NixModule, prefix="security.pam"):
        services: dict[str, ServiceEntry] = option()
        raw_map: dict[str, Any] = option()

    spec = inspect_contract(PamLike)
    assert spec.option_paths == [
        "security.pam.services.<name>.enable",
        "security.pam.raw_map",
    ]


def test_discover_contracts_finds_all_modules() -> None:
    contracts = discover_contracts()
    prefixes = {cls.prefix for cls in contracts}
    assert "boot.loader.grub" in prefixes
    assert "networking" in prefixes
    assert "programs.git" in prefixes
    assert "security.sudo" in prefixes
    assert "services.openssh" in prefixes
    assert "users.users" in prefixes
    assert "virtualisation.vmVariant" in prefixes


def test_nixpkgs_options_index_lookup_and_submodule_fallback() -> None:
    index = NixpkgsOptionsIndex(
        {
            "programs.git.enable": {"type": "boolean"},
            "users.users.<name>.uid": {"type": "signed integer"},
            "virtualisation.vmVariant": {"type": "submodule"},
            "virtualisation.cores": {"type": "signed integer"},
        }
    )
    assert index.has_option("programs.git.enable") is True
    assert index.has_option("users.users.<name>.uid") is True
    assert index.has_option("virtualisation.vmVariant.virtualisation.cores") is True
    assert index.get("virtualisation.vmVariant.virtualisation.cores") == {
        "type": "signed integer"
    }
    assert index.has_option("programs.git.nonexistent") is False
    assert index.has_option("virtualisation.vmVariant.virtualisation.fake") is False
    assert index.get("virtualisation.vmVariant.virtualisation.fake") is None


def test_nixpkgs_packages_index_lookup() -> None:
    index = NixpkgsPackagesIndex(
        {
            "git": {},
            "kdePackages.sddm": {},
            "python314Packages.qtile": {},
            "perl5Packages.DBI": {},
            "php84Extensions.redis": {},
            "rubyPackages_3_4.rubocop": {},
            "lua51Packages.lpeg": {},
        }
    )
    assert index.has_package("git") is True
    assert index.has_package("kdePackages.sddm") is True
    assert index.has_package("python3Packages.qtile") is True
    assert index.has_package("perlPackages.DBI") is True
    assert index.has_package("phpExtensions.redis") is True
    assert index.has_package("rubyPackages.rubocop") is True
    assert index.has_package("lua51Packages.lpeg") is True
    assert index.has_package("luaPackages.lpeg") is False
    assert index.has_package("python313Packages.qtile") is False
    assert index.has_package("missing-pkg") is False


def test_normalize_nix_package_set() -> None:
    assert (
        normalize_nix_package_set("python313Packages.qtile") == "python3Packages.qtile"
    )
    assert (
        normalize_nix_package_set("python314Packages.qtile") == "python3Packages.qtile"
    )
    assert normalize_nix_package_set("perl538Packages.DBI") == "perlPackages.DBI"
    assert normalize_nix_package_set("perl5Packages.DBI") == "perlPackages.DBI"
    assert normalize_nix_package_set("php84Extensions.redis") == "phpExtensions.redis"
    assert (
        normalize_nix_package_set("rubyPackages_3_4.rubocop") == "rubyPackages.rubocop"
    )

    for unchanged in ("python314", "lua51Packages.lpeg", "qt6.qtbase", "git"):
        assert normalize_nix_package_set(unchanged) == unchanged


def test_inspect_contract_ignores_non_string_resource_claims() -> None:
    @dataclass(frozen=True, slots=True)
    class DummyClaim(Claim):
        name: str

    class ServiceWithClaims(
        NixModule,
        prefix="services.demo",
        claims={"demo-pkg", PackageClaim("class-pkg"), DummyClaim("class-claim")},
    ):
        enable: bool = option(
            claims={"opt-pkg", PackageClaim("opt-pkg-typed"), DummyClaim("opt-claim")}
        )

    spec = inspect_contract(ServiceWithClaims)
    assert spec.package_claims == {"demo-pkg", "class-pkg", "opt-pkg", "opt-pkg-typed"}
