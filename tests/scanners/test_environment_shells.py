from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.state import ScanState
from nix_scribe.modules.nixos.environment.shells import Shells
from nix_scribe.modules.nixos.programs.bash import Bash
from nix_scribe.modules.nixos.programs.fish import Fish
from nix_scribe.modules.nixos.programs.zsh import Zsh
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.environment.shells import SHELL_PACKAGES, shells
from nix_scribe.scanners.programs.bash import bash as bash_scanner
from nix_scribe.scanners.programs.zsh import zsh as zsh_scanner
from nix_scribe.tools.eval import NixEvalResult


def _touch(root: Path, rel_path: str) -> None:
    target = root / rel_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("", encoding="utf-8")


def _write(root: Path, rel_path: str, content: str) -> None:
    target = root / rel_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def test_shells_scanner_empty(tmp_path: Path) -> None:
    assert shells.scan(SystemContext(tmp_path)) is None


def test_shells_scanner_ignores_non_login_and_unknown(tmp_path: Path) -> None:
    for path in (
        "/bin/sh",
        "/bin/rbash",
        "/usr/sbin/nologin",
        "/bin/false",
        "/usr/bin/git-shell",
        "/usr/bin/custom-shell",
    ):
        _touch(tmp_path, path)

    _write(
        tmp_path,
        "/etc/shells",
        """\
# /etc/shells: valid login shells

/bin/sh
/bin/rbash
/usr/sbin/nologin
/bin/false
/usr/bin/git-shell
/usr/bin/custom-shell
relative/path/zsh
""",
    )

    assert shells.scan(SystemContext(tmp_path)) is None


def test_shells_scanner_dedups_and_checks_existence(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/bin/zsh")
    _touch(tmp_path, "/bin/nu")
    _touch(tmp_path, "/usr/bin/nu")
    _touch(tmp_path, "/bin/tcsh")
    _touch(tmp_path, "/bin/csh")
    # /usr/bin/elvish intentionally missing on disk

    _write(
        tmp_path,
        "/etc/shells",
        """\
/bin/zsh
/usr/bin/zsh
/bin/nu
/usr/bin/nu
/bin/tcsh
/bin/csh
/usr/bin/elvish
""",
    )

    mod = shells.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.resolve_claims() == {"zsh", "nushell", "tcsh"}

    cfg = emit_config(mod, source="environment.shells", prefix=mod.prefix)
    entry = cfg.get(("environment", "shells"))
    assert entry.value == nix_with_expr(
        "pkgs",
        [nix_raw("zsh"), nix_raw("nushell"), nix_raw("tcsh")],
    )


def test_shells_scanner_skips_registered_program_shells(tmp_path: Path) -> None:
    for path in (
        "/bin/bash",
        "/usr/bin/zsh",
        "/usr/bin/fish",
        "/usr/bin/xonsh",
        "/usr/bin/nu",
    ):
        _touch(tmp_path, path)

    _write(
        tmp_path,
        "/etc/shells",
        """\
/bin/bash
/usr/bin/zsh
/usr/bin/fish
/usr/bin/xonsh
/usr/bin/nu
""",
    )

    class _XonshStub(NixModule, prefix="programs.xonsh"):
        enable: bool = option(nix_default=False)

    state = ScanState(
        results=[
            Bash(enable=True),
            Zsh(enable=True),
            Fish(enable=True),
            _XonshStub(enable=True),
        ]
    )

    mod = shells.scan(SystemContext(tmp_path), state=state)
    assert mod is not None
    assert mod.resolve_claims() == {"nushell"}


def test_shells_scanner_emits_bash_when_disabled_in_state(tmp_path: Path) -> None:
    _touch(tmp_path, "/bin/bash")
    _write(tmp_path, "/etc/shells", "/bin/bash\n")

    state = ScanState(results=[Bash(enable=False)])
    mod = shells.scan(SystemContext(tmp_path), state=state)
    assert mod is not None
    assert mod.resolve_claims() == {"bashInteractive"}


def test_shells_scanner_dash_requires_passwd_user(tmp_path: Path) -> None:
    _touch(tmp_path, "/bin/dash")
    _write(tmp_path, "/etc/shells", "/bin/dash\n")
    _write(
        tmp_path,
        "/etc/passwd",
        "root:x:0:0:root:/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/zsh\n",
    )

    assert shells.scan(SystemContext(tmp_path)) is None

    _write(
        tmp_path,
        "/etc/passwd",
        "root:x:0:0:root:/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/dash\n",
    )

    mod = shells.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.resolve_claims() == {"dash"}


def test_shells_scanner_phase_integration(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/bin/bash")
    _touch(tmp_path, "/usr/bin/zsh")
    _touch(tmp_path, "/usr/bin/nu")
    _write(tmp_path, "/etc/shells", "/usr/bin/bash\n/usr/bin/zsh\n/usr/bin/nu\n")

    scribe = NixScribe(
        scanners={
            "programs.bash": bash_scanner,
            "programs.zsh": zsh_scanner,
            "environment.shells": shells,
        },
        root_path=tmp_path,
    )
    config = scribe.scan()
    entry = config.get(("environment", "shells"))
    assert entry is not None
    assert entry.value == nix_with_expr("pkgs", [nix_raw("nushell")])


@pytest.mark.nix_eval
def test_all_allowlisted_shells_evaluate_against_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    all_packages = sorted(set(SHELL_PACKAGES.values()))
    mod = Shells(shells=nix_with_expr("pkgs", [nix_raw(attr) for attr in all_packages]))
    assert assert_nix_evaluates(mod).ok
