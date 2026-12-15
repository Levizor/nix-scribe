from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from nix_scribe.export.file_tree import FileTree
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.tools.eval import cli as eval_cli, nix_expr, verifier
from nix_scribe.tools.eval.cli import app, format_eval_json, format_eval_text
from nix_scribe.tools.eval.models import NixEvalError, NixEvalResult
from nix_scribe.tools.eval.nix_expr import (
    NIXPKGS_ENV_VAR,
    build_eval_expression,
    normalize_option_paths,
    resolve_nixpkgs_path,
    run_nix_instantiate_eval,
)
from nix_scribe.tools.eval.verifier import (
    check_nix_syntax,
    verify_file_tree,
    verify_nix_file,
    verify_nix_module,
)


def _make_fake_nixpkgs(root: Path) -> Path:
    eval_cfg = root / "nixos" / "lib" / "eval-config.nix"
    eval_cfg.parent.mkdir(parents=True, exist_ok=True)
    eval_cfg.write_text("{ ... }: {}\n", encoding="utf-8")
    return root


def test_resolve_nixpkgs_path_precedence_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    explicit = _make_fake_nixpkgs(tmp_path / "explicit")
    env_np = _make_fake_nixpkgs(tmp_path / "env")
    nix_path_np = _make_fake_nixpkgs(tmp_path / "nixpath")

    monkeypatch.setenv(NIXPKGS_ENV_VAR, str(env_np))
    assert resolve_nixpkgs_path(explicit) == explicit.resolve()
    assert resolve_nixpkgs_path() == env_np.resolve()

    with pytest.raises(
        RuntimeError, match="does not contain nixos/lib/eval-config.nix"
    ):
        resolve_nixpkgs_path(tmp_path / "invalid")

    monkeypatch.delenv(NIXPKGS_ENV_VAR)
    monkeypatch.setattr(
        nix_expr, "find_nix_instantiate", lambda: "/usr/bin/nix-instantiate"
    )
    monkeypatch.setattr(
        nix_expr.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            args=a[0], returncode=0, stdout=f"{nix_path_np}\n", stderr=""
        ),
    )
    assert resolve_nixpkgs_path() == nix_path_np.resolve()

    monkeypatch.setattr(
        nix_expr.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            args=a[0], returncode=1, stdout="", stderr="not found"
        ),
    )
    with pytest.raises(RuntimeError, match="Could not locate nixpkgs"):
        resolve_nixpkgs_path()


def test_run_nix_instantiate_eval_command_construction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        nix_expr, "find_nix_instantiate", lambda: "/usr/bin/nix-instantiate"
    )
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        recorded_cmds.append(cmd)
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="true\n", stderr=""
        )

    monkeypatch.setattr(nix_expr.subprocess, "run", fake_run)

    run_nix_instantiate_eval("1 + 1")
    assert recorded_cmds[-1] == [
        "/usr/bin/nix-instantiate",
        "--eval",
        "--strict",
        "--expr",
        "1 + 1",
    ]

    nix_file = tmp_path / "extract.nix"
    run_nix_instantiate_eval(
        file=nix_file,
        args={"maxDepth": "4"},
        argstrs={"system": "x86_64-linux"},
        json_output=True,
    )
    assert recorded_cmds[-1] == [
        "/usr/bin/nix-instantiate",
        "--eval",
        "--strict",
        "--json",
        "--arg",
        "maxDepth",
        "4",
        "--argstr",
        "system",
        "x86_64-linux",
        str(nix_file),
    ]

    with pytest.raises(ValueError, match="exactly one"):
        run_nix_instantiate_eval()
    with pytest.raises(ValueError, match="exactly one"):
        run_nix_instantiate_eval("true", file=nix_file)


def test_normalize_option_paths_and_build_eval_expression(tmp_path: Path) -> None:
    paths = normalize_option_paths(
        [
            "services.openssh.enable",
            'networking.hosts."127.0.0.1"',
            ("services", "openssh", "enable"),
        ]
    )
    assert paths == [
        ("services", "openssh", "enable"),
        ("networking", "hosts", "127.0.0.1"),
    ]

    mod_file = tmp_path / "mód-café.nix"
    mod_file.write_text("{ ... }: {}\n", encoding="utf-8")
    np_dir = _make_fake_nixpkgs(tmp_path / "nixpkgs")

    expr = build_eval_expression(
        mod_file,
        nixpkgs_path=np_dir,
        option_paths=paths,
        system="aarch64-linux",
        check_toplevel=True,
    )
    assert 'system = "aarch64-linux";' in expr
    assert "mód-café.nix" in expr
    assert "\\u" not in expr
    assert '[ "networking" "hosts" "127.0.0.1" ]' in expr
    assert "eval.config.system.build.toplevel.drvPath" in expr
    assert 'boot.loader.grub.device = lib.mkDefault "nodev";' in expr
    assert "system.stateVersion = lib.mkDefault lib.trivial.release;" in expr
    assert "builtins.pathExists v" in expr

    expr_custom_state = build_eval_expression(
        mod_file,
        nixpkgs_path=np_dir,
        option_paths=paths,
        check_toplevel=False,
        state_version="25.05",
    )
    assert "system.build.toplevel.drvPath" not in expr_custom_state
    assert 'system.stateVersion = lib.mkDefault "25.05";' in expr_custom_state


def test_verify_nix_file_directory_entry_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    np_dir = _make_fake_nixpkgs(tmp_path / "nixpkgs")
    src = tmp_path / "exported"
    src.mkdir()
    entry_file = src / "configuration.nix"
    entry_file.write_text("{ ... }: {}\n", encoding="utf-8")

    monkeypatch.setattr(
        verifier,
        "run_nix_instantiate_parse",
        lambda _paths: subprocess.CompletedProcess(
            args=["nix-instantiate"], returncode=0, stdout="", stderr=""
        ),
    )
    captured_exprs: list[str] = []

    def fake_eval(expr: str) -> subprocess.CompletedProcess[str]:
        captured_exprs.append(expr)
        return subprocess.CompletedProcess(
            args=["nix-instantiate"], returncode=0, stdout="true\n", stderr=""
        )

    monkeypatch.setattr(verifier, "run_nix_instantiate_eval", fake_eval)

    res = verify_nix_file(src, nixpkgs=np_dir)
    assert res.ok is True
    assert str(entry_file.resolve()) in captured_exprs[-1]

    with pytest.raises(NixEvalError, match="Entry module 'missing.nix' not found"):
        verify_nix_file(src, entry="missing.nix", nixpkgs=np_dir)


def test_verify_nix_file_and_module_mocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    np_dir = _make_fake_nixpkgs(tmp_path / "nixpkgs")
    mod_file = tmp_path / "demo.nix"
    mod_file.write_text("{ ... }: { services.openssh.enable = true; }\n")

    monkeypatch.setattr(
        verifier,
        "run_nix_instantiate_parse",
        lambda paths: subprocess.CompletedProcess(
            args=["nix-instantiate"], returncode=0, stdout="", stderr=""
        ),
    )
    syntax_res = verify_nix_file(mod_file, syntax_only=True)
    assert syntax_res.ok is True
    assert syntax_res.nixpkgs is None

    captured_exprs: list[str] = []

    def fake_eval(expr: str) -> subprocess.CompletedProcess[str]:
        captured_exprs.append(expr)
        return subprocess.CompletedProcess(
            args=["nix-instantiate"], returncode=0, stdout="true\n", stderr=""
        )

    monkeypatch.setattr(verifier, "run_nix_instantiate_eval", fake_eval)

    class DemoModule(NixModule, prefix="services.demo"):
        enable: bool = option()

    mod = DemoModule()
    mod.enable = True
    res = verify_nix_module(mod, nixpkgs=np_dir)
    assert res.ok is True
    assert res.checked_paths == ["services.demo.enable"]
    assert captured_exprs and '[ "services" "demo" "enable" ]' in captured_exprs[-1]

    # Eval failure raises NixEvalError with stderr
    monkeypatch.setattr(
        verifier,
        "run_nix_instantiate_eval",
        lambda _expr: subprocess.CompletedProcess(
            args=["nix-instantiate"],
            returncode=1,
            stdout="",
            stderr="error: value is a string while a list was expected",
        ),
    )
    with pytest.raises(NixEvalError, match="value is a string") as exc_info:
        verify_file_tree(
            FileTree({Path("configuration.nix"): "{ ... }: {}\n"}),
            nixpkgs=np_dir,
        )
    assert "value is a string" in exc_info.value.stderr

    # Syntax failure raises NixEvalError before eval
    monkeypatch.setattr(
        verifier,
        "run_nix_instantiate_parse",
        lambda _paths: subprocess.CompletedProcess(
            args=["nix-instantiate"],
            returncode=1,
            stdout="",
            stderr="error: syntax error, unexpected ';'",
        ),
    )
    with pytest.raises(NixEvalError, match="syntax error"):
        check_nix_syntax(mod_file)

    with pytest.raises(NixEvalError, match="Path does not exist"):
        verify_nix_file(tmp_path / "does-not-exist.nix")


def test_cli_formatting_and_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "configuration.nix"
    target.write_text("{ ... }: {}\n", encoding="utf-8")

    ok_result = NixEvalResult(
        ok=True,
        target=str(target),
        nixpkgs="/nix/store/demo-nixpkgs",
        checked_paths=["services.openssh.enable"],
        elapsed_seconds=0.85,
    )
    monkeypatch.setattr(eval_cli, "verify_nix_file", lambda *a, **kw: ok_result)
    runner = CliRunner()

    res_text = runner.invoke(app, [str(target), "--option", "services.openssh.enable"])
    assert res_text.exit_code == 0, res_text.output
    assert "[OK]" in res_text.stdout
    assert "services.openssh.enable" in res_text.stdout
    assert format_eval_text(ok_result) == res_text.stdout

    res_json = runner.invoke(app, [str(target), "--json"])
    assert res_json.exit_code == 0, res_json.output
    parsed = json.loads(res_json.stdout)
    assert parsed["ok"] is True
    assert parsed["checked_paths"] == ["services.openssh.enable"]
    assert json.loads(format_eval_json(ok_result)) == parsed

    def failing_verify(*args: Any, **kwargs: Any) -> NixEvalResult:
        raise NixEvalError("failed", target=str(target), stderr="type mismatch")

    monkeypatch.setattr(eval_cli, "verify_nix_file", failing_verify)
    res_fail = runner.invoke(app, [str(target), "--json"])
    assert res_fail.exit_code == 1
    fail_parsed = json.loads(res_fail.stdout)
    assert fail_parsed["ok"] is False
    assert fail_parsed["error"] == "type mismatch"
