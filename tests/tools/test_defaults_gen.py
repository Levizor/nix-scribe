from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.tools.defaults import cli as defaults_cli, extract
from nix_scribe.tools.defaults.cli import app
from nix_scribe.tools.defaults.extract import (
    DEFAULT_OUTPUT_PATH,
    EXTRACT_NIX_PATH,
    build_defaults_spec,
    collect_contract_option_paths,
    diff_defaults,
    extract_nixos_defaults,
    flatten_default_entries,
    format_defaults_json,
    is_valid_primitive,
)
from nix_scribe.tools.eval.nix_expr import resolve_nixpkgs_path


def test_is_valid_primitive_and_flatten_default_entries() -> None:
    assert is_valid_primitive(True) is True
    assert is_valid_primitive(42) is True
    assert is_valid_primitive(3.14) is True
    assert is_valid_primitive("") is True
    assert is_valid_primitive("us") is True
    assert is_valid_primitive("/nix/store/abc-foo/bin/bar") is False
    assert is_valid_primitive(None) is False
    assert is_valid_primitive(["a"]) is False

    raw = [
        {"segs": ["console", "keyMap"], "value": "us"},
        {"segs": ["empty", "null"], "value": None},
        {"segs": ["empty", "list"], "value": []},
        {"segs": ["empty", "dict"], "value": {}},
        {"segs": ["store", "path"], "value": "/nix/store/deadbeef-pkg/share"},
        {"segs": ["mixed", "list"], "value": ["ok", "/nix/store/deadbeef-pkg"]},
        {"segs": ["nested", "list"], "value": [["nested"]]},
        {"segs": ["valid", "list"], "value": [22, 443]},
        {
            "segs": ["services", "logind", "settings", "Login", "KillUserProcesses"],
            "value": False,
        },
        {
            "segs": ["services", "udisks2", "settings"],
            "value": {
                "udisks2.conf": {
                    "defaults": {"encryption": "luks2"},
                    "bad": "/nix/store/xyz-audit",
                    "empty": [],
                    "deep": {"a": {"b": {"too_deep": "dropped"}}},
                }
            },
        },
        {"segs": ["a", "b.c"], "value": "quoted"},
        {"segs": ["a", "b", "c"], "value": "split"},
    ]

    flattened = flatten_default_entries(raw, max_depth=4)
    assert flattened == {
        'a."b.c"': "quoted",
        "a.b.c": "split",
        "console.keyMap": "us",
        "services.logind.settings.Login.KillUserProcesses": False,
        'services.udisks2.settings."udisks2.conf".defaults.encryption': "luks2",
        "valid.list": [22, 443],
    }
    assert list(flattened.keys()) == sorted(flattened.keys())


class _DemoSubMod(NixModule):
    enable: bool = option()


class _DemoContract(NixModule, prefix="services.demo"):
    quoted: str = option('"foo.bar"')
    dynamic: dict[str, _DemoSubMod] = option()
    items: list[_DemoSubMod] = option()


def test_collect_contract_option_paths_and_build_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = collect_contract_option_paths()
    assert ("console", "keyMap") in paths
    assert ("services", "logind", "settings", "Login") in paths
    assert ("services", "printing", "allowFrom") in paths
    assert all("*" not in p and "<name>" not in p for p in paths)
    assert all(not any("<name>" in s or "*" in s for s in p) for p in paths)

    monkeypatch.setattr(extract, "discover_contracts", lambda _pkg: [_DemoContract])
    assert collect_contract_option_paths() == [("services", "demo", "foo.bar")]

    spec = build_defaults_spec(
        [("console", "keyMap"), ("services", "demo", "foo.bar")],
    )
    assert spec == {
        "paths": [["console", "keyMap"], ["services", "demo", "foo.bar"]],
    }
    assert EXTRACT_NIX_PATH.is_file()


def test_extract_nixos_defaults_mocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_nixpkgs = tmp_path / "nixpkgs"
    eval_cfg = fake_nixpkgs / "nixos" / "lib" / "eval-config.nix"
    eval_cfg.parent.mkdir(parents=True)
    eval_cfg.write_text("{ ... }: {}\n", encoding="utf-8")

    payload = [
        {"segs": ["console", "keyMap"], "value": "us"},
        {
            "segs": ["services", "logind", "settings", "Login", "KillUserProcesses"],
            "value": False,
        },
        {
            "segs": [
                "services",
                "udisks2",
                "settings",
                "udisks2.conf",
                "defaults",
                "encryption",
            ],
            "value": "luks2",
        },
        {"segs": ["bad", "store"], "value": "/nix/store/abc-foo"},
    ]
    captured_call: dict[str, object] = {}

    def fake_eval(
        expr: str | None = None,
        *,
        file: Path | None = None,
        args: dict[str, str] | None = None,
        argstrs: dict[str, str] | None = None,
        json_output: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        captured_call["expr"] = expr
        captured_call["file"] = file
        captured_call["args"] = args
        captured_call["argstrs"] = argstrs
        captured_call["json_output"] = json_output
        assert argstrs is not None
        spec_data = json.loads(Path(argstrs["specFile"]).read_text(encoding="utf-8"))
        captured_call["spec"] = spec_data
        return subprocess.CompletedProcess(
            args=["nix-instantiate"],
            returncode=0,
            stdout=json.dumps(payload),
            stderr="",
        )

    monkeypatch.setattr(extract, "run_nix_instantiate_eval", fake_eval)

    result = extract_nixos_defaults(fake_nixpkgs)
    assert result == {
        "console.keyMap": "us",
        "services.logind.settings.Login.KillUserProcesses": False,
        'services.udisks2.settings."udisks2.conf".defaults.encryption': "luks2",
    }
    assert captured_call["expr"] is None
    assert captured_call["file"] == EXTRACT_NIX_PATH
    assert captured_call["args"] == {"maxDepth": "4"}
    assert captured_call["json_output"] is True
    assert isinstance(captured_call["argstrs"], dict)
    assert captured_call["argstrs"]["nixpkgs"] == str(fake_nixpkgs.resolve())
    assert captured_call["argstrs"]["system"] == "x86_64-linux"
    assert isinstance(captured_call["spec"], dict)
    assert ["console", "keyMap"] in captured_call["spec"]["paths"]
    assert all(
        "<name>" not in segs and "*" not in segs
        for segs in captured_call["spec"]["paths"]
    )

    monkeypatch.setattr(
        extract,
        "run_nix_instantiate_eval",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=["nix-instantiate"],
            returncode=1,
            stdout="",
            stderr="error: evaluation failed",
        ),
    )
    with pytest.raises(RuntimeError, match="evaluation failed"):
        extract_nixos_defaults(fake_nixpkgs)


def test_diff_defaults_and_cli_write_and_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    added, removed, changed = diff_defaults(
        {"a": True, "b": "new", "c": 1},
        {"a": 1, "b": "old", "d": "extra"},
    )
    assert added == ["c"]
    assert removed == ["d"]
    assert changed == ["a", "b"]

    sample = {
        "console.keyMap": "us",
        "services.tailscale.port": 41641,
    }
    monkeypatch.setattr(defaults_cli, "extract_nixos_defaults", lambda *a, **kw: sample)
    runner = CliRunner()
    out_file = tmp_path / "defaults.json"

    res_missing = runner.invoke(app, ["--check", "--output", str(out_file)])
    assert res_missing.exit_code == 1
    assert "does not exist" in res_missing.output

    out_file.write_text("[1, 2, 3]\n", encoding="utf-8")
    res_non_dict = runner.invoke(app, ["--check", "--output", str(out_file)])
    assert res_non_dict.exit_code == 1
    assert "JSON object" in res_non_dict.output

    res_write = runner.invoke(app, ["--output", str(out_file)])
    assert res_write.exit_code == 0, res_write.output
    assert "Wrote 2 NixOS defaults" in res_write.output
    assert out_file.read_text(encoding="utf-8") == format_defaults_json(sample)

    res_ok = runner.invoke(app, ["--check", "--output", str(out_file)])
    assert res_ok.exit_code == 0, res_ok.output
    assert "in sync (2 defaults)" in res_ok.output

    out_file.write_text(
        json.dumps({"console.keyMap": "de", "stale.key": True}),
        encoding="utf-8",
    )
    res_drift = runner.invoke(app, ["--check", "--output", str(out_file)])
    assert res_drift.exit_code == 1
    assert "out of sync" in res_drift.output
    assert "+ services.tailscale.port" in res_drift.output
    assert "- stale.key" in res_drift.output
    assert "~ console.keyMap" in res_drift.output


@pytest.mark.nix_eval
def test_bundled_nixos_defaults_in_sync_with_pinned_nixpkgs() -> None:
    try:
        nixpkgs_path = resolve_nixpkgs_path()
    except RuntimeError as exc:
        pytest.skip(str(exc))

    generated = extract_nixos_defaults(nixpkgs_path)
    existing = json.loads(DEFAULT_OUTPUT_PATH.read_text(encoding="utf-8"))
    added, removed, changed = diff_defaults(generated, existing)
    assert not added and not removed and not changed, (
        f"Bundled nixos_defaults.json is out of sync with nixpkgs "
        f"(added={added}, removed={removed}, changed={changed}). "
        "Run `nix-scribe-defaults` to regenerate."
    )
    assert DEFAULT_OUTPUT_PATH.read_text(encoding="utf-8") == format_defaults_json(
        generated
    )
