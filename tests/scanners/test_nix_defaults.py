from collections.abc import Callable

import pytest

from nix_scribe.export.classic import ClassicExporter
from nix_scribe.export.exporter import ExportOptions, ModularizationLevel
from nix_scribe.export.expr import nix_annotated
from nix_scribe.export.flake_parts import FlakePartsExporter
from nix_scribe.export.ir import SystemConfiguration
from nix_scribe.export.renderer import NixRenderer
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.scanners.nix.defaults import LATEST_STATE_VERSION, defaults
from nix_scribe.tools.eval.verifier import NixEvalResult


def test_nix_defaults_scanner_is_opt_out() -> None:
    assert defaults.default_enabled is True
    assert defaults.name == "nix.defaults"


def test_nix_defaults_emits_single_module_with_expected_options() -> None:
    mod = defaults.scan()
    cfg = emit_config(mod, source=defaults.name)

    state_version = cfg.get(("system", "stateVersion"))
    assert state_version is not None
    assert state_version.value == LATEST_STATE_VERSION
    assert state_version.commented is False

    exp = cfg.get(("nix", "settings", "experimental-features"))
    assert exp is not None
    assert exp.value == ["nix-command", "flakes"]
    assert exp.commented is False
    assert exp.comment and "experimental" in exp.comment

    unfree = cfg.get(("nixpkgs", "config", "allowUnfree"))
    assert unfree is not None
    assert unfree.value is True
    assert unfree.commented is True


def test_nix_defaults_stays_in_one_file_across_modularization_levels() -> None:
    cfg = emit_config(defaults.scan(), source=defaults.name)
    classic = ClassicExporter()

    m1_tree = classic.export(
        cfg, ExportOptions(modularization=ModularizationLevel.HIGH_LEVEL)
    )
    assert "nix.nix" in m1_tree
    assert "# nixpkgs.config.allowUnfree = true;" in m1_tree["nix.nix"]
    assert f'system.stateVersion = "{LATEST_STATE_VERSION}";' in m1_tree["nix.nix"]
    assert "nix.settings.experimental-features = [" in m1_tree["nix.nix"]

    m2_tree = classic.export(
        cfg, ExportOptions(modularization=ModularizationLevel.COMPONENT_LEVEL)
    )
    assert "nix/defaults.nix" in m2_tree
    assert "# nixpkgs.config.allowUnfree = true;" in m2_tree["nix/defaults.nix"]

    fp_tree = FlakePartsExporter().export(cfg)
    assert "modules/nix/defaults.nix" in fp_tree
    assert "# nixpkgs.config.allowUnfree = true;" in fp_tree["modules/nix/defaults.nix"]


def test_commented_option_omitted_when_no_comments() -> None:
    cfg = emit_config(defaults.scan(), source=defaults.name)
    rendered = NixRenderer(ExportOptions(include_comments=False)).render_configuration(
        cfg
    )
    assert "allowUnfree" not in rendered
    assert f'system.stateVersion = "{LATEST_STATE_VERSION}";' in rendered
    assert "nix.settings.experimental-features = [" in rendered


def test_active_option_overrides_commented_suggestion() -> None:
    cfg = SystemConfiguration()
    cfg.set_option(
        ("nixpkgs", "config", "allowUnfree"),
        True,
        comment="suggestion",
        commented=True,
        source="nix.defaults",
    )
    conflict = cfg.set_option(
        ("nixpkgs", "config", "allowUnfree"),
        False,
        source="custom.module",
    )
    assert conflict is None
    rec = cfg.get(("nixpkgs", "config", "allowUnfree"))
    assert rec is not None
    assert rec.value is False
    assert rec.commented is False


def test_commented_multiline_option_prefixes_every_line() -> None:
    class Sample(NixModule, prefix="sample"):
        items: list[str] = option()

    cfg = emit_config(
        Sample(items=nix_annotated(["a", "b"], "", commented=True)),
        source="sample",
    )
    rendered = NixRenderer().render_configuration(cfg, include_source_headers=False)
    assert (
        rendered
        == """\
{
  # sample.items = [
  #   "a"
  #   "b"
  # ];
}
"""
    )


@pytest.mark.nix_eval
def test_nix_defaults_evaluates_in_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    assert assert_nix_evaluates(defaults.scan()).ok
