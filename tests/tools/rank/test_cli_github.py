from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from nix_scribe.tools.rank import cli as rank_cli, github_issues
from nix_scribe.tools.rank.cli import app, format_rank_json, format_rank_markdown
from nix_scribe.tools.rank.github_issues import (
    create_module_issue,
    fetch_open_module_issue_prefixes,
    format_module_issue_body,
    format_module_issue_title,
    parse_module_issue_prefix,
)
from nix_scribe.tools.rank.models import RankedModule, RankReport


def _sample_report() -> RankReport:
    return RankReport(
        channel="nixos-unstable",
        categories=["services", "hardware"],
        total_candidates=100,
        filtered_count=2,
        modules=[
            RankedModule(
                prefix="services.printing",
                category="services",
                package_name="cups",
                package_source="package_option",
                option_count=12,
                has_settings=False,
                debian_package="cups",
                arch_package="cups",
                fedora_package="cups",
                distro_count=3,
                debian_popularity=45.0,
                arch_popularity=35.0,
                score=40.0,
            ),
            RankedModule(
                prefix="hardware.bluetooth",
                category="hardware",
                package_name="bluez",
                package_source="package_option",
                option_count=8,
                has_settings=True,
                debian_package="bluez",
                arch_package="bluez",
                fedora_package="bluez",
                distro_count=3,
                debian_popularity=30.0,
                arch_popularity=50.0,
                score=40.0,
            ),
        ],
    )


def test_github_issue_parsing_formatting_and_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert parse_module_issue_prefix("[Module]: services.chrony") == "services.chrony"
    assert (
        parse_module_issue_prefix("[module]: hardware.bluetooth support")
        == "hardware.bluetooth"
    )
    assert parse_module_issue_prefix("feat: unrelated issue") is None

    mod = _sample_report().modules[1]
    assert format_module_issue_title(mod) == "[Module]: hardware.bluetooth"
    body = format_module_issue_body(mod)
    assert "### Target Component" in body
    assert "hardware.bluetooth" in body
    assert "`nix-scribe-probe bluez`" in body
    assert "`hardware.bluetooth.settings.*`" in body

    assert (
        create_module_issue(mod, dry_run=True)
        == "[dry-run] [Module]: hardware.bluetooth"
    )

    monkeypatch.setattr(github_issues, "_find_gh", lambda: "/usr/bin/gh")
    monkeypatch.setattr(
        github_issues.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=json.dumps(
                [
                    {"title": "[Module]: services.chrony"},
                    {"title": "unrelated"},
                ]
            ),
            stderr="",
        ),
    )
    assert fetch_open_module_issue_prefixes() == {"services.chrony"}

    created_cmds: list[list[str]] = []

    def fake_create(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        created_cmds.append(cmd)
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="https://github.com/Levizor/nix-scribe/issues/999\n",
            stderr="",
        )

    monkeypatch.setattr(github_issues.subprocess, "run", fake_create)
    url = create_module_issue(mod, repo="Levizor/nix-scribe")
    assert url == "https://github.com/Levizor/nix-scribe/issues/999"
    assert "--label" in created_cmds[0]
    assert "module" in created_cmds[0]


def test_cli_table_json_markdown_dry_run_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _sample_report()
    monkeypatch.setattr(rank_cli, "build_rank_report", lambda **kw: report)
    runner = CliRunner()

    res_table = runner.invoke(app, ["--top", "2"])
    assert res_table.exit_code == 0, res_table.output
    plain_table = typer.unstyle(res_table.stdout)
    assert "services.printing" in plain_table
    assert "hardware.bluetooth" in plain_table

    res_md = runner.invoke(app, ["--markdown"])
    assert res_md.exit_code == 0, res_md.output
    assert res_md.stdout == format_rank_markdown(report)
    assert "| 1 | `services.printing` | `cups` |" in res_md.stdout

    res_json = runner.invoke(app, ["--json"])
    assert res_json.exit_code == 0, res_json.output
    parsed = json.loads(res_json.stdout)
    assert parsed["total_candidates"] == 100
    assert json.loads(format_rank_json(report)) == parsed

    out_file = tmp_path / "rank.json"
    res_file = runner.invoke(app, ["--json", "-o", str(out_file)])
    assert res_file.exit_code == 0
    assert json.loads(out_file.read_text(encoding="utf-8")) == parsed

    res_dry = runner.invoke(app, ["--markdown", "--create-issues", "--dry-run"])
    assert res_dry.exit_code == 0, res_dry.output
    assert "[dry-run] [Module]: services.printing" in res_dry.stdout
    assert "[dry-run] [Module]: hardware.bluetooth" in res_dry.stdout

    res_conflict = runner.invoke(app, ["--json", "--markdown"])
    assert res_conflict.exit_code != 0
    assert "--json and --markdown cannot be used together" in typer.unstyle(
        res_conflict.output
    )

    res_bad_dry = runner.invoke(app, ["--dry-run"])
    assert res_bad_dry.exit_code != 0
    assert "--dry-run can only be used with --create-issues" in typer.unstyle(
        res_bad_dry.output
    )
