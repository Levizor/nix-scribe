from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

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

    raw = {
        "console.keyMap": "us",
        "empty.null": None,
        "empty.list": [],
        "empty.dict": {},
        "store.path": "/nix/store/deadbeef-pkg/share",
        "mixed.list": ["ok", "/nix/store/deadbeef-pkg"],
        "nested.list": [["nested"]],
        "valid.list": [22, 443],
        "services.journald.settings.Journal": {
            "Audit": "keep",
            "BadStore": "/nix/store/xyz-audit",
            "Empty": [],
        },
        "services.udisks2.settings": {
            "udisks2.conf": {
                "defaults": {"encryption": "luks2"},
                "deep": {"a": {"b": {"too_deep": "dropped"}}},
            }
        },
        "users.users.<name>.description": "",
    }

    flattened = flatten_default_entries(raw, max_depth=4)
    assert flattened == {
        "console.keyMap": "us",
        "services.journald.settings.Journal.Audit": "keep",
        "services.udisks2.settings.udisks2.conf.defaults.encryption": "luks2",
        "users.users.<name>.description": "",
        "valid.list": [22, 443],
    }
    assert list(flattened.keys()) == sorted(flattened.keys())


def test_collect_contract_option_paths_and_build_spec() -> None:
    concrete, wildcards = collect_contract_option_paths()
    assert ("console", "keyMap") in concrete
    assert ("services", "journald", "settings", "Journal") in concrete
    assert ("users", "users", "<name>", "description") in wildcards
    assert all("*" not in p and "<name>" not in p for p in concrete)
    assert all("<name>" in p and "*" not in p for p in wildcards)

    spec = build_defaults_spec(
        [("console", "keyMap")],
        [("users", "users", "<name>", "description")],
    )
    assert spec == {
        "concrete": [["console", "keyMap"]],
        "wildcard": [["users", "users", "<name>", "description"]],
    }
    assert EXTRACT_NIX_PATH.is_file()


def test_extract_nixos_defaults_mocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_nixpkgs = tmp_path / "nixpkgs"
    eval_cfg = fake_nixpkgs / "nixos" / "lib" / "eval-config.nix"
    eval_cfg.parent.mkdir(parents=True)
    eval_cfg.write_text("{ ... }: {}\n", encoding="utf-8")

    payload = {
        "console.keyMap": "us",
        "services.logind.settings.Login": {"KillUserProcesses": False},
        "bad.store": "/nix/store/abc-foo",
    }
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
    }
    assert captured_call["expr"] is None
    assert captured_call["file"] == EXTRACT_NIX_PATH
    assert captured_call["args"] == {"maxDepth": "4"}
    assert captured_call["json_output"] is True
    assert isinstance(captured_call["argstrs"], dict)
    assert captured_call["argstrs"]["nixpkgs"] == str(fake_nixpkgs.resolve())
    assert captured_call["argstrs"]["system"] == "x86_64-linux"
    assert isinstance(captured_call["spec"], dict)
    assert ["console", "keyMap"] in captured_call["spec"]["concrete"]
    assert ["users", "users", "<name>", "description"] in captured_call["spec"][
        "wildcard"
    ]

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
