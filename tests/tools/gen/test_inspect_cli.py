from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import typer
from nix_scribe_tools.gen import (
    OptionSummary,
    PrefixInspection,
    app,
    format_inspection_json,
    format_inspection_text,
    inspect_prefix,
)
from nix_scribe_tools.nixpkgs_data import NixpkgsOptionsIndex
from typer.testing import CliRunner

from tests.tools.gen.test_scaffold import SAMPLE_OPTIONS

INSPECT_SAMPLE_OPTIONS: dict[str, dict[str, Any]] = {
    "services.chrony.enable": {
        "type": "boolean",
        "default": {"_type": "literalExpression", "text": "false"},
        "example": {"_type": "literalExpression", "text": "true"},
        "description": "Whether to enable {option}`services.chrony`.\n",
        "readOnly": False,
        "declarations": ["nixos/modules/services/networking/ntp/chrony.nix"],
    },
    "services.chrony.servers": {
        "type": "list of string",
        "default": {"_type": "literalMD", "text": "config.networking.timeServers"},
        "example": {
            "_type": "literalExpression",
            "text": '[\n  "0.nixos.pool.ntp.org"\n]',
        },
        "description": "NTP servers to sync from.",
        "readOnly": False,
        "declarations": [
            "nixos/modules/services/networking/ntp/chrony.nix",
            "nixos/modules/services/networking/ntp/extra.nix",
        ],
    },
    "services.chrony.legacyDefault": {
        "type": "string",
        "defaultText": {"_type": "literalExpression", "text": "pkgs.chrony"},
        "description": "Read-only option.",
        "readOnly": True,
        "declarations": [{"name": "nixos/modules/services/networking/ntp/chrony.nix"}],
    },
    "services.chrony._module.args": {
        "type": "attribute set",
        "description": "Internal module args.",
        "readOnly": False,
        "declarations": ["nixos/modules/internal.nix"],
    },
}


def test_inspect_prefix_extracts_metadata_and_declarations() -> None:
    report = inspect_prefix("services.chrony", INSPECT_SAMPLE_OPTIONS)

    assert isinstance(report, PrefixInspection)
    assert report.prefix == "services.chrony"
    assert report.declarations == (
        "nixos/modules/services/networking/ntp/chrony.nix",
        "nixos/modules/services/networking/ntp/extra.nix",
    )
    assert [opt.path for opt in report.options] == [
        "services.chrony.enable",
        "services.chrony.legacyDefault",
        "services.chrony.servers",
    ]

    enable_opt = report.options[0]
    assert enable_opt == OptionSummary(
        path="services.chrony.enable",
        type="boolean",
        default="false",
        example="true",
        description="Whether to enable services.chrony.",
        read_only=False,
        declarations=("nixos/modules/services/networking/ntp/chrony.nix",),
    )

    legacy_opt = report.options[1]
    assert legacy_opt.default == "pkgs.chrony"
    assert legacy_opt.read_only is True

    servers_opt = report.options[2]
    assert servers_opt.default == "config.networking.timeServers"
    assert servers_opt.example == '[\n  "0.nixos.pool.ntp.org"\n]'

    with pytest.raises(ValueError, match="No NixOS options found"):
        inspect_prefix("services.missing", INSPECT_SAMPLE_OPTIONS)


def test_format_inspection_text_and_json() -> None:
    report = inspect_prefix("services.chrony", INSPECT_SAMPLE_OPTIONS)

    text = format_inspection_text(report)
    assert "Prefix: services.chrony (3 options)" in text
    assert "  - nixos/modules/services/networking/ntp/chrony.nix" in text
    assert "  - nixos/modules/services/networking/ntp/extra.nix" in text
    assert "services.chrony.enable\n" in text
    assert "  default: false\n" in text
    assert "  example: true\n" in text
    assert "services.chrony.legacyDefault [readOnly]\n" in text
    assert '  example:\n    [\n      "0.nixos.pool.ntp.org"\n    ]\n' in text

    payload = json.loads(format_inspection_json(report))
    assert payload["prefix"] == "services.chrony"
    assert payload["option_count"] == 3
    assert payload["declarations"] == [
        "nixos/modules/services/networking/ntp/chrony.nix",
        "nixos/modules/services/networking/ntp/extra.nix",
    ]
    assert len(payload["options"]) == 3
    assert payload["options"][0]["path"] == "services.chrony.enable"
    assert payload["options"][1]["read_only"] is True


def test_cli_stdout_and_file_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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


def test_cli_inspect_text_json_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        NixpkgsOptionsIndex,
        "from_channel",
        classmethod(
            lambda cls, *args, **kwargs: NixpkgsOptionsIndex(INSPECT_SAMPLE_OPTIONS)
        ),
    )
    runner = CliRunner()

    res_text = runner.invoke(app, ["services.chrony", "--inspect"])
    assert res_text.exit_code == 0, res_text.output
    assert "Prefix: services.chrony (3 options)" in res_text.stdout
    assert "nixos/modules/services/networking/ntp/chrony.nix" in res_text.stdout

    res_json = runner.invoke(app, ["services.chrony", "--inspect", "--json"])
    assert res_json.exit_code == 0, res_json.output
    parsed = json.loads(res_json.stdout)
    assert parsed["prefix"] == "services.chrony"
    assert parsed["option_count"] == 3

    out_json = tmp_path / "chrony.json"
    res_file = runner.invoke(
        app, ["services.chrony", "--inspect", "--json", "-o", str(out_json)]
    )
    assert res_file.exit_code == 0
    assert json.loads(out_json.read_text(encoding="utf-8")) == parsed

    res_bad_flag = runner.invoke(app, ["services.chrony", "--json"])
    assert res_bad_flag.exit_code != 0
    assert "--json can only be used with --inspect" in typer.unstyle(
        res_bad_flag.output
    )

    res_missing = runner.invoke(app, ["services.nope", "--inspect"])
    assert res_missing.exit_code == 1
