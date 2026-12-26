from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.programs.nano import Nano
from nix_scribe.scanners.programs.nano import nano


def test_nano_scanner_basic(tmp_path):
    assert nano.scan
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/nano").touch()

    context = SystemContext(tmp_path)
    mod = nano.scan(context)

    assert isinstance(mod, Nano)
    assert mod.enable is True
    assert not mod.nanorc
    assert mod.resolve_claims() == {"nano"}

    cfg = mod.to_config()
    assert cfg.get(("programs", "nano", "enable")).value is True
    assert ("programs", "nano", "nanorc") not in cfg


def test_nano_scanner_not_found(tmp_path):
    assert nano.scan
    context = SystemContext(tmp_path)
    assert nano.scan(context) is None


def test_nano_scanner_with_nanorc(tmp_path):
    assert nano.scan
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/nano").touch()

    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/nanorc").write_text("set tabsize 4")

    context = SystemContext(tmp_path)
    mod = nano.scan(context)

    assert isinstance(mod, Nano)
    assert mod.enable is True
    assert mod.nanorc == "set tabsize 4"

    cfg = mod.to_config()
    assert cfg.get(("programs", "nano", "enable")).value is True
    assert cfg.get(("programs", "nano", "nanorc")).value == "set tabsize 4"


def test_nano_scanner_with_commented_nanorc(tmp_path):
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/nano").touch()
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/nanorc").write_text("\n# comment only\n")

    context = SystemContext(tmp_path)
    mod = nano.scan(context)

    assert isinstance(mod, Nano)
    assert not mod.nanorc
    cfg = mod.to_config()
    assert ("programs", "nano", "nanorc") not in cfg


def test_nano_scanner_strips_comments_and_distro_includes(tmp_path):
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/nano").touch()
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/nanorc").write_text(
        '## Stock header\n# set autoindent\nset colonparsing\n\ninclude "/usr/share/nano/*.nanorc"\nset stateflags\n',
        encoding="utf-8",
    )

    mod = nano.scan(SystemContext(tmp_path))
    assert isinstance(mod, Nano)
    assert mod.nanorc == "set colonparsing\nset stateflags"
