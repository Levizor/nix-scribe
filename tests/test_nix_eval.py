from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import (
    ClassicExporter,
    ExportOptions,
    FlakeExporter,
    ModularizationLevel,
    SystemConfiguration,
    nix_raw,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.boot.loader.grub import Grub
from nix_scribe.modules.nixos.boot.loader.systemd_boot import SystemdBoot
from nix_scribe.modules.nixos.networking.networking import Networking
from nix_scribe.modules.nixos.programs.bash import Bash
from nix_scribe.modules.nixos.programs.git import Git
from nix_scribe.modules.nixos.programs.vim import Vim
from nix_scribe.modules.nixos.programs.zsh import Zsh
from nix_scribe.modules.nixos.security.sudo import Sudo
from nix_scribe.modules.nixos.services.openssh import OpenSSH
from nix_scribe.modules.nixos.users.users import UserEntry, Users
from nix_scribe.nixscribe import NixScribe
from nix_scribe.tools.eval import NixEvalError, NixEvalResult

GENERIC_SYSTEM_ROOT = Path(__file__).parent / "systems" / "generic"


@pytest.mark.nix_eval
def test_builtin_contracts_evaluate_against_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    openssh = OpenSSH()
    openssh.enable = True
    openssh.ports = [22, 2222]
    openssh.settings = {"PermitRootLogin": "no", "PasswordAuthentication": False}
    assert assert_nix_evaluates(openssh).ok

    net = Networking()
    net.hostName = "workstation"
    net.hosts = {"127.0.0.1": ["localhost"]}
    assert assert_nix_evaluates(net).ok

    users = Users()
    alice = UserEntry()
    alice.isNormalUser = True
    alice.extraGroups = ["wheel"]
    alice.shell = nix_raw("pkgs.bash")
    users.users = {"alice": alice}
    assert assert_nix_evaluates(users).ok

    sudo = Sudo()
    sudo.enable = True
    sudo.wheelNeedsPassword = True
    assert assert_nix_evaluates(sudo).ok

    grub = Grub()
    grub.enable = True
    grub.efiSupport = True
    assert assert_nix_evaluates(grub).ok

    sd_boot = SystemdBoot()
    sd_boot.enable = True
    assert assert_nix_evaluates(sd_boot).ok

    for mod_cls in (Vim, Git, Bash, Zsh):
        mod = mod_cls()
        mod.enable = True
        assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_companion_asset_evaluates_cleanly(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    cfg = SystemConfiguration()
    cfg.set_option(
        ("environment", "etc", "demo-app.conf", "source"),
        Asset("demo-app.conf", "enabled=true\n"),
        source="demo",
    )
    res = assert_nix_evaluates(cfg)
    assert res.ok
    assert res.checked_paths == ['environment.etc."demo-app.conf".source']


@pytest.mark.nix_eval
def test_generic_system_exported_configs_evaluate_against_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    modules = ScannerLoader().discover()
    scribe = NixScribe(
        scanners=modules,
        root_path=GENERIC_SYSTEM_ROOT,
        use_sudo=False,
    )
    cfg = scribe.scan()
    assert cfg

    # tests/systems/generic/etc/passwd assigns zsh/fish login shells without shell configs
    cfg.set_option(("programs", "zsh", "enable"), True, source="programs.zsh")
    cfg.set_option(("programs", "fish", "enable"), True, source="programs.fish")

    for level in ModularizationLevel:
        res = assert_nix_evaluates(
            cfg,
            exporter=ClassicExporter(),
            export_options=ExportOptions(modularization=level),
        )
        assert res.ok

    flake_res = assert_nix_evaluates(
        cfg,
        exporter=FlakeExporter(),
        export_options=ExportOptions(modularization=ModularizationLevel.HIGH_LEVEL),
    )
    assert flake_res.ok


@pytest.mark.nix_eval
def test_eval_catches_invalid_types_enums_missing_pkgs_syntax_and_assets(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bad_type = tmp_path / "bad-type.nix"
    bad_type.write_text('{ ... }: { services.openssh.ports = "not-a-list"; }\n')
    with pytest.raises(NixEvalError, match="services.openssh.ports"):
        assert_nix_evaluates(bad_type, option_paths=["services.openssh.ports"])

    bad_enum = tmp_path / "bad-enum.nix"
    bad_enum.write_text(
        "{ ... }: { services.openssh.enable = true; "
        'services.openssh.settings.PermitRootLogin = "definitely-invalid"; }\n'
    )
    with pytest.raises(NixEvalError, match="PermitRootLogin"):
        assert_nix_evaluates(
            bad_enum, option_paths=["services.openssh.settings.PermitRootLogin"]
        )

    missing_pkgs = tmp_path / "missing-pkgs.nix"
    missing_pkgs.write_text("{ ... }: { environment.systemPackages = [ pkgs.vim ]; }\n")
    with pytest.raises(NixEvalError, match="undefined variable 'pkgs'"):
        assert_nix_evaluates(missing_pkgs)

    bad_syntax = tmp_path / "bad-syntax.nix"
    bad_syntax.write_text("{ ... }: { services.openssh.enable = ; }\n")
    with pytest.raises(NixEvalError, match="syntax error"):
        assert_nix_evaluates(bad_syntax)

    missing_asset = tmp_path / "missing-asset.nix"
    missing_asset.write_text(
        '{ ... }: { environment.etc."demo.conf".source = ./does-not-exist.conf; }\n'
    )
    with pytest.raises(NixEvalError, match="does-not-exist.conf"):
        assert_nix_evaluates(
            missing_asset,
            option_paths=['environment.etc."demo.conf".source'],
        )
    with pytest.raises(NixEvalError, match="Referenced path does not exist"):
        assert_nix_evaluates(
            missing_asset,
            option_paths=['environment.etc."demo.conf".source'],
            check_toplevel=False,
        )

    zsh_user = Users()
    bob = UserEntry()
    bob.isNormalUser = True
    bob.shell = nix_raw("pkgs.zsh")
    zsh_user.users = {"bob": bob}
    with pytest.raises(NixEvalError, match="programs.zsh.enable"):
        assert_nix_evaluates(zsh_user)
