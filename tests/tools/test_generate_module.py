import sys
import types
from typing import Any

import pytest
from typer.testing import CliRunner

from nix_scribe.lib.introspection import inspect_contract
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.nixpkgs_data import NixpkgsOptionsIndex
from nix_scribe.tools.generate_module import (
    MappedType,
    app,
    generate_module_source,
    map_nix_type,
)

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


@pytest.mark.parametrize(
    ("nix_type", "expected"),
    [
        ("boolean", MappedType("bool")),
        ("null or boolean", MappedType("bool")),
        ("signed integer", MappedType("int")),
        ("16 bit unsigned integer; between 0 and 65535", MappedType("int")),
        ("floating point number", MappedType("float")),
        ("string", MappedType("str")),
        ("string, not containing newlines or colons", MappedType("str")),
        ("null or (string, not containing newlines or colons)", MappedType("str")),
        ("absolute path, not containing newlines or colons", MappedType("str")),
        ('one of "a", "b"', MappedType("str")),
        ('strings concatenated with "\\n"', MappedType("str")),
        ("list of string", MappedType("list[str]")),
        (
            "list of (string, not containing newlines or colons)",
            MappedType("list[str]"),
        ),
        (
            "list of package",
            MappedType("list[Any]", requires_any=True, requires_pkgs=True),
        ),
        ("package", MappedType("Any", requires_any=True, requires_pkgs=True)),
        ("attribute set of string", MappedType("dict[str, str]")),
        (
            "open submodule of (JSON value)",
            MappedType("dict[str, Any]", requires_any=True),
        ),
        (
            "string or (positive integer, meaning >0)",
            MappedType("str | int"),
        ),
        (
            'one of "default", "all" or list of string',
            MappedType("str | list[str]"),
        ),
        (
            'one of "a or b", "c"',
            MappedType("str"),
        ),
        (
            "string or absolute path",
            MappedType("str"),
        ),
        (
            "signed integer or floating point number",
            MappedType("int | float"),
        ),
        (
            "list of (string or signed integer)",
            MappedType("list[str | int]"),
        ),
        (
            'strings concatenated with "\\n" or (list of string) convertible to it',
            MappedType("str | list[str]"),
        ),
        (
            "package or absolute path",
            MappedType("Any", requires_any=True, requires_pkgs=True),
        ),
    ],
)
def test_map_nix_type(nix_type: str, expected: MappedType) -> None:
    assert map_nix_type(nix_type) == expected


def test_generate_module_source_roundtrip_passes_contract_validation() -> None:
    source = generate_module_source("services.demo", SAMPLE_OPTIONS)

    assert "readonlyFlag" not in source
    assert 'from_: str = option("from")' in source
    assert 'log_level: str = option("log-level")' in source
    assert 'package: Any = option(arguments={"pkgs"})' in source
    assert "settings: dict[str, Any] = option()" in source
    assert "extra_key" not in source
    # Static namespace with 2 leaves (< default threshold 3) flattens into parent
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


def test_cli_stdout_and_file_output(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        NixpkgsOptionsIndex,
        "from_channel",
        classmethod(lambda cls, *args, **kwargs: NixpkgsOptionsIndex(SAMPLE_OPTIONS)),
    )
    runner = CliRunner()

    res_stdout = runner.invoke(app, ["services.demo", "--class-name", "CustomDemo"])
    assert res_stdout.exit_code == 0
    assert 'class CustomDemo(NixModule, prefix="services.demo"):' in res_stdout.stdout

    out_file = tmp_path / "demo.py"
    res_file = runner.invoke(app, ["services.demo", "-o", str(out_file)])
    assert res_file.exit_code == 0
    assert out_file.exists()
    assert 'class Demo(NixModule, prefix="services.demo"):' in out_file.read_text(
        encoding="utf-8"
    )

    res_err = runner.invoke(app, ["services.doesnotexist"])
    assert res_err.exit_code == 1
