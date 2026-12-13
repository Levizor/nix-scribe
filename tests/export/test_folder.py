from nix_scribe.export.ast import (
    AttrSetNode,
    BindingNode,
    CommentNode,
    EmptyLineNode,
)
from nix_scribe.export.folder import NixAttrFolder
from nix_scribe.export.ir import OptionRecord, SystemConfiguration
from nix_scribe.lib.emitter import emit_config
from nix_scribe.modules.nixos.networking.networkmanager import (
    NetworkManager,
    NetworkManagerWifi,
)


def test_fold_multi_child_with_single_child_collapse():
    mod = NetworkManager(
        enable=True,
        dns="dnsmasq",
        dhcp="internal",
        wifi=NetworkManagerWifi(powersave=False),
        settings={"main": {"plugins": "keyfile"}},
    )
    cfg = emit_config(mod, source="networking.networkmanager")

    folder = NixAttrFolder()
    nodes = folder.fold_configuration(cfg)

    assert nodes == (
        CommentNode("--- networkmanager: NetworkManager configuration ---"),
        BindingNode(
            path=("networking", "networkmanager"),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("enable",), value=True),
                    BindingNode(path=("dns",), value="dnsmasq"),
                    BindingNode(path=("dhcp",), value="internal"),
                    BindingNode(path=("wifi", "powersave"), value=False),
                    BindingNode(path=("settings", "main", "plugins"), value="keyfile"),
                )
            ),
        ),
    )


def test_fold_nested_multi_child_subtrees():
    mod = NetworkManager(
        enable=True,
        wifi=NetworkManagerWifi(powersave=False, backend="iwd"),
    )
    cfg = emit_config(mod, source="networking.networkmanager")

    nodes = NixAttrFolder().fold_configuration(cfg, include_source_headers=False)

    assert nodes == (
        BindingNode(
            path=("networking", "networkmanager"),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("enable",), value=True),
                    BindingNode(
                        path=("wifi",),
                        value=AttrSetNode(
                            items=(
                                BindingNode(path=("powersave",), value=False),
                                BindingNode(path=("backend",), value="iwd"),
                            )
                        ),
                    ),
                )
            ),
        ),
    )


def test_fold_single_deep_option_never_opens_attrset():
    cfg = SystemConfiguration()
    cfg.set_option(("networking", "networkmanager", "enable"), True, source="nm")

    nodes = NixAttrFolder().fold_configuration(cfg, include_source_headers=False)
    assert nodes == (
        BindingNode(path=("networking", "networkmanager", "enable"), value=True),
    )


def test_multi_scanner_blocks_fold_independently_preserving_headers():
    cfg = SystemConfiguration()
    cfg.sources["boot.loader.grub"] = "GRUB Bootloader"
    cfg.set_option(
        ("boot", "loader", "grub", "enable"), True, source="boot.loader.grub"
    )
    cfg.set_option(
        ("boot", "loader", "grub", "efiSupport"), True, source="boot.loader.grub"
    )
    cfg.set_option(("boot", "loader", "timeout"), 5, source="boot.loader.grub")

    cfg.sources["boot.kernel"] = "Kernel configuration"
    cfg.set_option(("boot", "kernelModules"), ["kvm-amd"], source="boot.kernel")
    cfg.set_option(("boot", "kernelParams"), ["quiet"], source="boot.kernel")

    nodes = NixAttrFolder().fold_configuration(cfg)
    assert nodes == (
        CommentNode("--- grub: GRUB Bootloader ---"),
        BindingNode(
            path=("boot", "loader"),
            value=AttrSetNode(
                items=(
                    BindingNode(
                        path=("grub",),
                        value=AttrSetNode(
                            items=(
                                BindingNode(path=("enable",), value=True),
                                BindingNode(path=("efiSupport",), value=True),
                            )
                        ),
                    ),
                    BindingNode(path=("timeout",), value=5),
                )
            ),
        ),
        EmptyLineNode(),
        CommentNode("--- kernel: Kernel configuration ---"),
        BindingNode(
            path=("boot",),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("kernelModules",), value=["kvm-amd"]),
                    BindingNode(path=("kernelParams",), value=["quiet"]),
                )
            ),
        ),
    )


def test_fold_flat_mode_preserves_full_paths_and_conflict_comments():
    cfg = SystemConfiguration()
    cfg.sources["networking.first"] = "First"
    cfg.set_option(
        ("networking", "hostName"),
        "alpha",
        comment="from /etc/hostname",
        source="networking.first",
    )
    cfg.set_option(("networking", "enableIPv6"), False, source="networking.first")
    cfg.set_option(("networking", "hostName"), "beta", source="networking.second")

    nodes = NixAttrFolder().fold_configuration(cfg, flat=True)
    assert nodes == (
        CommentNode("--- first: First ---"),
        BindingNode(
            path=("networking", "hostName"),
            value="alpha",
            comment="FIXME: Conflict! 'networking.second' attempted to set 'beta' | from /etc/hostname",
        ),
        BindingNode(path=("networking", "enableIPv6"), value=False),
    )


def test_fold_sourceless_from_dict_folds_globally_without_banners():
    cfg = SystemConfiguration.from_dict(
        {
            "networking": {
                "hostName": "box",
                "networkmanager": {"enable": True, "dns": "dnsmasq"},
            }
        }
    )

    nodes = NixAttrFolder().fold_configuration(cfg)
    assert all(not isinstance(n, CommentNode) for n in nodes)
    assert nodes == (
        BindingNode(
            path=("networking",),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("hostName",), value="box"),
                    BindingNode(
                        path=("networkmanager",),
                        value=AttrSetNode(
                            items=(
                                BindingNode(path=("enable",), value=True),
                                BindingNode(path=("dns",), value="dnsmasq"),
                            )
                        ),
                    ),
                )
            ),
        ),
    )


def test_fold_records_direct_empty():
    assert NixAttrFolder().fold_records([]) == ()
    rec = OptionRecord(path=("a", "b"), value=1)
    assert NixAttrFolder().fold_records([rec]) == (BindingNode(("a", "b"), 1),)


def test_fold_commented_sibling_alongside_active_option():
    cfg = SystemConfiguration()
    cfg.set_option(("boot", "plymouth", "enable"), True, source="boot.plymouth")
    cfg.set_option(
        ("boot", "plymouth", "theme"),
        "ubuntu-logo",
        commented=True,
        source="boot.plymouth",
    )

    nodes = NixAttrFolder().fold_configuration(cfg, include_source_headers=False)
    assert nodes == (
        BindingNode(
            path=("boot", "plymouth"),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("enable",), value=True),
                    BindingNode(path=("theme",), value="ubuntu-logo", commented=True),
                )
            ),
        ),
    )


def test_fold_all_commented_subtree_does_not_open_active_attrset():
    cfg = SystemConfiguration()
    cfg.set_option(
        ("boot", "plymouth", "theme"),
        "ubuntu-logo",
        commented=True,
        source="boot.plymouth",
    )
    cfg.set_option(
        ("boot", "plymouth", "font"),
        "/etc/font.ttf",
        commented=True,
        source="boot.plymouth",
    )

    nodes = NixAttrFolder().fold_configuration(cfg, include_source_headers=False)
    assert nodes == (
        BindingNode(
            path=("boot", "plymouth", "theme"), value="ubuntu-logo", commented=True
        ),
        BindingNode(
            path=("boot", "plymouth", "font"), value="/etc/font.ttf", commented=True
        ),
    )


def test_fold_active_parent_with_all_commented_nested_branch():
    cfg = SystemConfiguration()
    cfg.set_option(("boot", "kernelParams"), ["quiet"], source="boot")
    cfg.set_option(("boot", "plymouth", "theme"), "bgrt", commented=True, source="boot")
    cfg.set_option(
        ("boot", "plymouth", "font"), "/etc/f.ttf", commented=True, source="boot"
    )

    nodes = NixAttrFolder().fold_configuration(cfg, include_source_headers=False)
    assert nodes == (
        BindingNode(
            path=("boot",),
            value=AttrSetNode(
                items=(
                    BindingNode(path=("kernelParams",), value=["quiet"]),
                    BindingNode(
                        path=("plymouth", "theme"), value="bgrt", commented=True
                    ),
                    BindingNode(
                        path=("plymouth", "font"), value="/etc/f.ttf", commented=True
                    ),
                )
            ),
        ),
    )
