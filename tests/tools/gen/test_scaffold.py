from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from nix_scribe_tools.gen import generate_module_source
from nix_scribe_tools.introspection import inspect_contract
from nix_scribe_tools.nixpkgs_data import NixpkgsOptionsIndex

from nix_scribe.lib.nix_module import NixModule

SAMPLE_OPTIONS: dict[str, dict[str, Any]] = {
    "services.demo.enable": {
        "type": "boolean",
        "description": "Enable demo service.",
        "readOnly": False,
    },
    "services.demo.port": {
        "type": "16 bit unsigned integer; between 0 and 65535 (both inclusive)",
        "description": "Listening port.",
        "readOnly": False,
    },
    "services.demo.package": {
        "type": "package",
        "description": "The demo package to use.",
        "readOnly": False,
    },
    "services.demo.from": {
        "type": "null or string",
        "description": "Sender address.",
        "readOnly": False,
    },
    "services.demo.log-level": {
        "type": 'one of "info", "debug"',
        "description": "Log verbosity.",
        "readOnly": False,
    },
    "services.demo.readonlyFlag": {
        "type": "boolean",
        "description": "Internal flag.",
        "readOnly": True,
    },
    "services.demo.settings": {
        "type": "open submodule of (JSON value)",
        "description": "Freeform settings.",
        "readOnly": False,
    },
    "services.demo.settings.extra-key": {
        "type": "boolean",
        "description": "Known freeform key.",
        "readOnly": False,
    },
    "services.demo.tls.enable": {
        "type": "boolean",
        "description": "Enable TLS.",
        "readOnly": False,
    },
    "services.demo.tls.certFile": {
        "type": "null or absolute path",
        "description": "Path to certificate.",
        "readOnly": False,
    },
    "services.demo.hosts": {
        "type": "attribute set of (submodule)",
        "description": "Virtual hosts.",
        "readOnly": False,
    },
    "services.demo.hosts.<name>.root": {
        "type": "string",
        "description": "Document root.",
        "readOnly": False,
    },
    "services.demo.rules": {
        "type": "list of (submodule)",
        "description": "Firewall rules.",
        "readOnly": False,
    },
    "services.demo.rules.*.action": {
        "type": "string",
        "description": "Rule action.",
        "readOnly": False,
    },
}


def _exec_generated_module(source: str, module_name: str) -> types.ModuleType:
    mod = types.ModuleType(module_name)
    sys.modules[module_name] = mod
    try:
        exec(compile(source, f"<{module_name}>", "exec"), mod.__dict__)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return mod


def test_generate_module_source_roundtrip_passes_contract_validation() -> None:
    source = generate_module_source("services.demo", SAMPLE_OPTIONS)

    assert "readonlyFlag" not in source
    assert 'from_: str = option("from")' in source
    assert 'log_level: str = option("log-level")' in source
    assert 'package: Any = option(arguments={"pkgs"})' in source
    assert "settings: dict[str, Any] = option()" in source
    assert "extra_key" not in source
    # Static namespace with fewer leaves than threshold flattens into parent
    assert "class DemoTls" not in source
    assert 'tls_enable: bool = option("tls.enable")' in source
    assert 'tls_certFile: str = option("tls.certFile")' in source
    # Variable submodules (<name> / *) always remain dedicated subclasses
    assert "class DemoHostsEntry(NixModule):" in source
    assert "class DemoRulesItem(NixModule):" in source

    mod = _exec_generated_module(source, "_test_gen_demo")
    try:
        demo_cls = mod.Demo
        assert issubclass(demo_cls, NixModule)
        spec = inspect_contract(demo_cls)
        index = NixpkgsOptionsIndex(SAMPLE_OPTIONS)

        for opt in spec.option_paths:
            assert index.has_option(opt), f"Generated invalid option path: {opt}"

        assert "services.demo.enable" in spec.option_paths
        assert "services.demo.from" in spec.option_paths
        assert "services.demo.log-level" in spec.option_paths
        assert "services.demo.settings" in spec.option_paths
        assert "services.demo.tls.enable" in spec.option_paths
        assert "services.demo.tls.certFile" in spec.option_paths
        assert "services.demo.hosts.<name>.root" in spec.option_paths
        assert "services.demo.rules.*.action" in spec.option_paths
    finally:
        sys.modules.pop("_test_gen_demo", None)


def test_generate_module_source_min_submodule_options_threshold() -> None:
    source = generate_module_source(
        "services.demo", SAMPLE_OPTIONS, min_submodule_options=2
    )
    assert "class DemoTls(NixModule):" in source
    assert "tls: DemoTls = option()" in source

    mod = _exec_generated_module(source, "_test_gen_threshold")
    try:
        spec = inspect_contract(mod.Demo)
        assert "services.demo.tls.enable" in spec.option_paths
        assert "services.demo.tls.certFile" in spec.option_paths
    finally:
        sys.modules.pop("_test_gen_threshold", None)


def test_generate_module_source_root_inline_wildcard() -> None:
    groups_opts = {
        "users.groups": {
            "type": "attribute set of (submodule)",
            "description": "Additional groups.",
            "readOnly": False,
        },
        "users.groups.<name>.gid": {
            "type": "null or signed integer",
            "description": "Group ID.",
            "readOnly": False,
        },
        "users.groups.<name>.members": {
            "type": "list of (string, not containing newlines or colons)",
            "description": "Group members.",
            "readOnly": False,
        },
    }
    source = generate_module_source("users.groups", groups_opts)
    assert "class GroupsEntry(NixModule):" in source
    assert "members: list[str] = option()" in source
    assert "groups: dict[str, GroupsEntry] = option(inline=True)" in source
    assert "from typing import Any" not in source

    mod = _exec_generated_module(source, "_test_gen_groups")
    try:
        spec = inspect_contract(mod.Groups)
        assert spec.option_paths == [
            "users.groups.<name>.gid",
            "users.groups.<name>.members",
        ]
    finally:
        sys.modules.pop("_test_gen_groups", None)


def test_generate_module_source_max_depth() -> None:
    source = generate_module_source("services.demo", SAMPLE_OPTIONS, max_depth=1)
    assert "class DemoTls" not in source
    assert "class DemoHostsEntry" not in source
    assert "hosts: dict[str, Any] = option()" in source
    assert "rules: list[dict[str, Any]] = option()" in source

    mod = _exec_generated_module(source, "_test_gen_depth")
    try:
        spec = inspect_contract(mod.Demo)
        index = NixpkgsOptionsIndex(SAMPLE_OPTIONS)
        for opt in spec.option_paths:
            assert index.has_option(opt), f"Generated invalid option path: {opt}"
    finally:
        sys.modules.pop("_test_gen_depth", None)


def test_generate_module_source_with_comments() -> None:
    source = generate_module_source(
        "services.demo",
        {"services.demo.enable": SAMPLE_OPTIONS["services.demo.enable"]},
        include_comments=True,
    )
    assert 'enable: bool = option(comment="Enable demo service.")' in source


def test_generate_module_source_missing_prefix_raises() -> None:
    with pytest.raises(ValueError, match="No writable NixOS options"):
        generate_module_source("services.nonexistent", SAMPLE_OPTIONS)


def test_generate_module_source_scaffolds_static_nix_defaults() -> None:
    opts: dict[str, dict[str, Any]] = {
        "services.widget.enable": {
            "type": "boolean",
            "default": {"_type": "literalExpression", "text": "false"},
            "readOnly": False,
        },
        "services.widget.port": {
            "type": "port",
            "default": {"_type": "literalExpression", "text": "8080"},
            "readOnly": False,
        },
        "services.widget.allowFrom": {
            "type": "list of string",
            "default": {"_type": "literalExpression", "text": '[ "localhost" ]'},
            "readOnly": False,
        },
        "services.widget.dynamicFlag": {
            "type": "boolean",
            "default": {"_type": "literalExpression", "text": "true"},
            "defaultText": {
                "_type": "literalExpression",
                "text": "!config.isContainer",
            },
            "readOnly": False,
        },
        "services.widget.package": {
            "type": "package",
            "default": {"_type": "literalExpression", "text": "pkgs.widget"},
            "readOnly": False,
        },
        "services.widget.entries": {
            "type": "attribute set of (submodule)",
            "readOnly": False,
        },
        "services.widget.entries.<name>.enabled": {
            "type": "boolean",
            "default": {"_type": "literalExpression", "text": "true"},
            "readOnly": False,
        },
    }

    source = generate_module_source("services.widget", opts)
    assert "enable: bool = option(nix_default=False)" in source
    assert "port: int = option(nix_default=8080)" in source
    assert "allowFrom: list[str] = option(nix_default=['localhost'])" in source
    assert "dynamicFlag: bool = option()" in source
    assert 'package: Any = option(arguments={"pkgs"})' in source
    # Wildcard submodule fields must not emit nix_default
    assert "enabled: bool = option()" in source

    mod = _exec_generated_module(source, "_test_gen_defaults")
    try:
        spec = inspect_contract(mod.Widget)
        assert spec.option_defaults == {
            "services.widget.enable": False,
            "services.widget.port": 8080,
            "services.widget.allowFrom": ["localhost"],
        }
    finally:
        sys.modules.pop("_test_gen_defaults", None)


def test_generate_module_source_places_enable_first() -> None:
    opts: dict[str, dict[str, Any]] = {
        "services.widget.appendConfig": {"type": "string", "readOnly": False},
        "services.widget.clientMaxBodySize": {"type": "string", "readOnly": False},
        "services.widget.enable": {"type": "boolean", "readOnly": False},
        "services.widget.sub.autoStart": {"type": "boolean", "readOnly": False},
        "services.widget.sub.enable": {"type": "boolean", "readOnly": False},
    }

    source = generate_module_source("services.widget", opts, min_submodule_options=1)
    assert source.index("enable: bool = option()") < source.index(
        "appendConfig: str = option()"
    )
    sub_block = source.split("class WidgetSub")[1].split("class Widget(")[0]
    assert sub_block.index("enable: bool = option()") < sub_block.index(
        "autoStart: bool = option()"
    )
