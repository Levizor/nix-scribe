from typing import Any

from nix_scribe.export.expr import (
    AnnotatedExpr,
    CallExpr,
    InlineComment,
    NixExpr,
    RawExpr,
    WithExpr,
    collect_expr_assets,
    nix_annotated,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.export.ir import SystemConfiguration
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule, option


def test_nix_expr_nodes_are_not_str_subclasses():
    exprs: list[NixExpr] = [
        nix_raw("if config.foo then 1 else 2"),
        nix_call("builtins.readFile", Asset("nginx.conf", "worker_processes 1;")),
        nix_with_expr("pkgs", [nix_raw("curl")]),
        InlineComment("User-installed"),
        nix_annotated(nix_raw("curl"), "from ubuntu:curl"),
    ]
    for expr in exprs:
        assert isinstance(expr, NixExpr)
        assert not isinstance(expr, str)


def test_collect_expr_assets_discovers_nested_assets():
    a1 = Asset("extra.conf", "listen 80;")
    a2 = Asset("banner.txt", "hello")
    a3 = Asset("alpha.txt", "first")

    expr = nix_call("builtins.readFile", a1)
    wrapped = nix_with_expr(
        "pkgs", [nix_annotated(nix_call("lib.mkDefault", a2), "note")]
    )

    assert collect_expr_assets(expr) == [a1]
    assert collect_expr_assets(wrapped) == [a2]
    assert collect_expr_assets({"k": [expr, wrapped]}) == [a1, a2]
    assert collect_expr_assets(frozenset({a1, a2, a3})) == [a3, a2, a1]


def test_nix_module_resolve_assets_tracks_assets_inside_nix_expr():
    class Nginx(NixModule, prefix="services.nginx"):
        enable: bool = option()
        extraConfig: Any = option()

    asset = Asset("nginx-extra.conf", "server_tokens off;\n")
    mod = Nginx(enable=True, extraConfig=nix_call("builtins.readFile", asset))

    assert mod.resolve_assets() == {asset}

    cfg = emit_config(mod, source="services.nginx")
    assert asset in cfg.all_assets()
    record = cfg.get(("services", "nginx", "extraConfig"))
    assert record is not None
    assert isinstance(record.value, CallExpr)
    assert record.value.func == "builtins.readFile"
    assert record.value.args == (asset,)
    assert isinstance(RawExpr("pkgs.zsh"), RawExpr)
    assert isinstance(WithExpr("pkgs", []), WithExpr)

    block_ann = nix_annotated(
        nix_annotated(True, "inner comment"),
        "outer comment",
    )
    inline_ann = nix_annotated(nix_raw("git"), "from arch:git", inline=True)
    assert isinstance(block_ann, AnnotatedExpr) and block_ann.inline is False
    assert isinstance(inline_ann, AnnotatedExpr) and inline_ann.inline is True

    cfg_from_dict = SystemConfiguration.from_dict(
        {
            "security": {
                "sudo": {
                    "keepTerminfo": block_ann,
                }
            },
            "programs": {
                "git": {
                    "package": inline_ann,
                }
            },
        }
    )
    sudo_rec = cfg_from_dict.get(("security", "sudo", "keepTerminfo"))
    assert sudo_rec is not None
    assert sudo_rec.value is True
    assert sudo_rec.comment == "outer comment | inner comment"

    git_rec = cfg_from_dict.get(("programs", "git", "package"))
    assert git_rec is not None
    assert git_rec.value == inline_ann
    assert git_rec.comment is None
